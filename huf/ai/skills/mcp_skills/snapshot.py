# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Fetch one skill from an MCP server into memory and validate it. Writes nothing.

The whole snapshot (entry, SKILL.md and every wanted text file) comes in ONE MCP session with a
bounded number of reads in flight and an overall deadline (site config
``huf_mcp_skill_fetch_deadline``, default 60 seconds, always kept below the web server's
``http_timeout``), so import and refresh cannot hold a web
worker for the length of ``n`` handshakes. The byte caps are applied while the files arrive; one
response that is already on the wire is still buffered whole by the MCP SDK (see
``huf.ai.mcp_support.resources`` for the limit and why).

Only text files are stored. Scripts and binaries are skipped with a warning (Huf has no host-side
execution for skills, and a stored script invites "run this" instructions). So are files whose path
is not storable: unsafe or hidden, longer than 140 characters (the ``Skill File.file_path`` Data
field), or containing ``<`` or ``>`` (Frappe would rewrite such a path as markup).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from huf.ai.mcp_support import resources
from huf.ai.skills.importer import SkillImportError, _parse_frontmatter
from huf.ai.skills.mcp_skills.diff import canonical_json, compute_baseline, sha256_text, truncate
from huf.ai.skills.validation import MAX_SKILL_BYTES, MAX_SKILL_FILES, validate_frontmatter
from huf.huf.doctype.skill.skill import (
	MAX_SKILL_FILE_BYTES,
	get_skill_files_total_limit,
	skill_file_path_error,
)

# Text files are stored. ``text/*`` is accepted only for non-script extensions.
TEXT_EXTENSIONS = {".md", ".txt", ".json", ".yaml", ".yml", ".csv"}
TEXT_MIME_TYPES = {"application/json", "application/yaml", "application/x-yaml"}
SCRIPT_EXTENSIONS = {
	".py", ".sh", ".bash", ".zsh", ".fish", ".ps1", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts",
	".tsx", ".jsx", ".rb", ".pl", ".php", ".lua", ".go", ".java", ".rs", ".c", ".cc", ".cpp", ".h",
	".cs", ".kt", ".swift", ".ipynb", ".exe", ".dll", ".so", ".jar", ".wasm",
}  # fmt: skip

# Frontmatter keys that are never read (remote text cannot grant tools or wiring).
DROPPED_KEYS = ("huf", "allowed-tools", "allowed_tools")

DATA_FIELD_MAX = 140  # Frappe Data fields
FETCH_DEADLINE_CONF_KEY = "huf_mcp_skill_fetch_deadline"
DEFAULT_FETCH_DEADLINE_SECONDS = 60.0
DEFAULT_HTTP_TIMEOUT_SECONDS = 120  # bench's gunicorn ``-t`` / nginx ``proxy_read_timeout`` default
HTTP_TIMEOUT_MARGIN_SECONDS = 15  # time left for access checks, the insert and the response


def is_text_candidate(rel_path: str, mime_type: str | None) -> bool:
	ext = ("." + rel_path.rsplit(".", 1)[-1].lower()) if "." in rel_path.rsplit("/", 1)[-1] else ""
	if ext in SCRIPT_EXTENSIONS:
		return False
	mime = (mime_type or "").split(";")[0].strip().lower()
	return ext in TEXT_EXTENSIONS or mime.startswith("text/") or mime in TEXT_MIME_TYPES


def get_fetch_deadline() -> float:
	"""Seconds one import or refresh may spend fetching.

	Site config ``huf_mcp_skill_fetch_deadline`` (default 60), clamped to ``http_timeout - 15`` so the
	clear timeout error always arrives before gunicorn or nginx gives up on the request.
	"""
	try:
		value = float(frappe.conf.get(FETCH_DEADLINE_CONF_KEY))
	except (TypeError, ValueError):
		value = DEFAULT_FETCH_DEADLINE_SECONDS
	if not value > 0:
		value = DEFAULT_FETCH_DEADLINE_SECONDS
	http_timeout = cint(frappe.conf.get("http_timeout")) or DEFAULT_HTTP_TIMEOUT_SECONDS
	ceiling = max(1, http_timeout - HTTP_TIMEOUT_MARGIN_SECONDS)
	return float(min(value, ceiling))


def discovery_failure(exc: Exception) -> SkillImportError:
	return SkillImportError(_("Could not read skills from the MCP server: {0}").format(truncate(exc, 300)))


def _source_digest(files: list[dict], skill_md_uri: str, skill_md_digest: str) -> str:
	"""sha256 over the sorted ``uri:digest`` lines of the stored set (SKILL.md included)."""
	lines = sorted([f"{skill_md_uri}:{skill_md_digest}", *[f"{f['uri']}:{f['digest']}" for f in files]])
	return sha256_text("\n".join(lines))


def _path_problem(rel: str) -> str | None:
	"""Why a supporting file's path cannot be stored, or None."""
	if skill_file_path_error(rel) or any(part.startswith(".") for part in rel.split("/")):
		return _("unsafe or hidden path")
	if len(rel) > DATA_FIELD_MAX:
		return _("path longer than {0} characters").format(DATA_FIELD_MAX)
	if "<" in rel or ">" in rel:
		return _("path contains '<' or '>'")
	return None


@dataclass
class Snapshot:
	"""A skill fetched and validated in memory. Nothing in here has touched the database."""

	server: str
	uri: str
	discovery_mode: str
	name: str
	title: str
	description: str
	version: str
	author: str
	instructions: str
	files: list[dict]  # file_path, uri, content, size, digest, mime_type
	skill_md_digest: str
	source_digest: str
	warnings: list[str] = field(default_factory=list)
	skipped: list[dict] = field(default_factory=list)  # {file_path, reason}

	def fields(self) -> dict[str, str]:
		return {
			"title": self.title,
			"description": self.description,
			"version": self.version,
			"author": self.author,
			"instructions": self.instructions,
		}

	def baseline(self) -> str:
		return compute_baseline(self.fields(), [(f["file_path"], f["content"]) for f in self.files])

	def file_rows(self) -> list[dict]:
		return [
			{
				"file_path": f["file_path"],
				"content": f["content"],
				"size": f["size"],
				"digest": f["digest"],
				"mime_type": f["mime_type"],
			}
			for f in self.files
		]


class _Planner:
	"""Runs inside the fetch session once SKILL.md has arrived: validate it, pick the files to read."""

	def __init__(self, total_limit: int):
		self.total_limit = total_limit
		self.warnings: list[str] = []
		self.skipped: list[dict] = []
		self.wanted: dict[str, Any] = {}  # file uri -> SkillFile
		self.skill_md_digest = ""
		self.name = self.title = self.version = self.author = self.body = ""
		self.description = ""

	def __call__(self, entry, skill_md: str):
		# The session may retry the whole operation; start from a clean slate each time.
		self.warnings = list(entry.warnings or [])
		self.skipped = []
		self.wanted = {}
		self.skill_md_digest = sha256_text(skill_md)
		files = list(entry.files or [])
		if len(files) > MAX_SKILL_FILES:
			frappe.throw(_("The skill has more than {0} files.").format(MAX_SKILL_FILES), SkillImportError)
		self._check_skill_md(entry, skill_md, files)
		self._select(entry, files)
		return list(self.wanted.values())

	def _check_skill_md(self, entry, skill_md: str, files: list) -> None:
		item = next((f for f in files if f.uri == entry.uri), None)
		if item is not None and item.digest and item.digest != self.skill_md_digest:
			frappe.throw(
				_("SKILL.md does not match the digest the server declared; nothing was imported."),
				SkillImportError,
			)
		parsed = _parse_frontmatter(skill_md)
		if parsed is None:
			frappe.throw(_("SKILL.md does not contain a valid frontmatter block."), SkillImportError)
		frontmatter, self.body = parsed

		# The fetched frontmatter must say what the server's entry said (SEP-2640).
		if entry.frontmatter is not None:
			differing = sorted(
				key
				for key in set(frontmatter) | set(entry.frontmatter)
				if canonical_json(frontmatter.get(key)) != canonical_json(entry.frontmatter.get(key))
			)
			if differing:
				frappe.throw(
					_(
						"SKILL.md frontmatter differs from the server's entry ({0}); nothing was imported."
					).format(", ".join(str(k) for k in differing)),
					SkillImportError,
				)

		for key in DROPPED_KEYS:
			if key in frontmatter:
				self.warnings.append(
					_("Frontmatter '{0}' was ignored: remote skills cannot grant tools or wiring.").format(
						key
					)
				)
		if frontmatter.get("disable-model-invocation") is True:
			self.warnings.append(
				_("The server marks this skill disable-model-invocation; it is imported with auto load off.")
			)
		for key in DROPPED_KEYS:
			frontmatter.pop(key, None)

		frontmatter, name_warnings = validate_frontmatter(frontmatter, entry.skill_path.rsplit("/", 1)[-1])
		self.warnings.extend(name_warnings)
		if not self.body.strip():
			self.warnings.append(_("SKILL.md has no instructions after the frontmatter."))
		if (
			entry.frontmatter is None
			and entry.description
			and entry.description != frontmatter["description"]
		):
			self.warnings.append(
				_("The server's listing described this skill differently; SKILL.md was used.")
			)

		metadata = frontmatter.get("metadata") if isinstance(frontmatter.get("metadata"), dict) else {}
		self.name = frontmatter["name"]
		self.description = frontmatter["description"]
		title = frontmatter.get("title") if isinstance(frontmatter.get("title"), str) else None
		self.title = title or metadata.get("title") or self.name.replace("-", " ").title()
		self.version = metadata.get("version") or (
			frontmatter.get("version") if isinstance(frontmatter.get("version"), str) else ""
		)
		self.author = metadata.get("author") or (
			frontmatter.get("author") if isinstance(frontmatter.get("author"), str) else ""
		)

	def _select(self, entry, files: list) -> None:
		"""Decide what to fetch before any further read, so unwanted files cost nothing."""
		for item in files:
			if item.uri == entry.uri:
				continue
			rel = item.rel_path or ""
			problem = _path_problem(rel)
			if problem:
				self.skipped.append({"file_path": rel, "reason": problem})
			elif not is_text_candidate(rel, item.mime_type):
				self.skipped.append({"file_path": rel, "reason": _("not a text file")})
			elif item.size is not None and item.size > MAX_SKILL_FILE_BYTES:
				self.skipped.append({"file_path": rel, "reason": _too_large()})
			else:
				self.wanted[item.uri] = item
		declared = sum(item.size or 0 for item in self.wanted.values())
		if declared > self.total_limit:
			frappe.throw(
				_("The skill's supporting files declare {0} bytes; the limit is {1}.").format(
					declared, self.total_limit
				),
				SkillImportError,
			)


def _too_large() -> str:
	return _("over the {0} byte per-file limit").format(MAX_SKILL_FILE_BYTES)


def fetch_snapshot(server_doc, uri: str) -> Snapshot:
	"""Fetch SKILL.md and its text files in one session and validate everything. Writes nothing."""
	total_limit = get_skill_files_total_limit()
	planner = _Planner(total_limit)
	deadline = get_fetch_deadline()
	try:
		data = resources.read_skill_snapshot(
			server_doc,
			uri,
			planner,
			max_file_bytes=MAX_SKILL_FILE_BYTES,
			max_total_bytes=min(total_limit, MAX_SKILL_BYTES),
			deadline=deadline,
		)
	except resources.SnapshotTimeout as exc:
		raise SkillImportError(
			_(
				"The MCP server did not deliver the skill within {0} seconds; nothing was imported. "
				"The server may be slow: try again later, or ask an administrator to raise the web "
				"server's http_timeout."
			).format(f"{deadline:g}")
		) from exc
	except resources.SizeMismatch as exc:
		raise SkillImportError(_("{0} Nothing was imported.").format(exc)) from exc
	except resources.SnapshotTooLarge as exc:
		raise SkillImportError(
			_("The skill's supporting files are larger than the {0} byte limit.").format(total_limit)
		) from exc
	except SkillImportError:
		raise
	except Exception as exc:
		raise discovery_failure(exc) from exc

	entry = data.entry
	if not entry.supported:
		frappe.throw(
			_("This skill cannot be imported: {0}").format(entry.unsupported_reason), SkillImportError
		)
	if entry.uri != uri or data.skill_md is None:
		frappe.throw(_("The server answered with a different skill than requested."), SkillImportError)
	return _build(server_doc, uri, entry, planner, data, total_limit)


def _build(server_doc, uri, entry, planner: _Planner, data, total_limit: int) -> Snapshot:
	skipped = list(planner.skipped)
	stored: list[dict] = []
	total = 0
	for item in sorted(planner.wanted.values(), key=lambda f: f.rel_path):
		rel = item.rel_path
		reason = data.skipped.get(item.uri)
		if reason:
			skipped.append(
				{"file_path": rel, "reason": _too_large() if reason == "too_large" else _("not a text file")}
			)
			continue
		text = data.texts[item.uri]
		size = len(text.encode("utf-8"))
		total += size
		if size > MAX_SKILL_FILE_BYTES or total > total_limit or total > MAX_SKILL_BYTES:
			frappe.throw(
				_("The skill's supporting files are larger than the {0} byte limit.").format(total_limit),
				SkillImportError,
			)
		digest = sha256_text(text)
		if item.digest and item.digest != digest:
			frappe.throw(
				_("File {0} does not match the digest the server declared; nothing was imported.").format(
					rel
				),
				SkillImportError,
			)
		stored.append(
			{
				"file_path": rel,
				"uri": item.uri,
				"content": text,
				"size": size,
				"digest": digest,
				"mime_type": truncate(item.mime_type),
			}
		)

	warnings = list(planner.warnings)
	for row in skipped:
		warnings.append(_("Skipped {0}: {1}.").format(row["file_path"], row["reason"]))
	return Snapshot(
		server=server_doc.name,
		uri=uri,
		discovery_mode=entry.discovery_mode,
		name=planner.name,
		title=truncate(planner.title),
		description=planner.description,
		version=truncate(planner.version),
		author=truncate(planner.author),
		instructions=planner.body,
		files=stored,
		skill_md_digest=planner.skill_md_digest,
		source_digest=_source_digest(stored, uri, planner.skill_md_digest),
		warnings=warnings,
		skipped=skipped,
	)
