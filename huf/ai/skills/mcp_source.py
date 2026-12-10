# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Import Agent Skills from an MCP server into Huf as Draft skills (and refresh them).

Trust model (SEP-2640: skills are data, never a higher authority than the host's own config):

* Everything a server sends is untrusted text. Nothing here executes it or writes it to disk.
* An imported skill is created ``Draft`` with ``source_type = "MCP"``. A System Manager reviews the
  instructions and files and sets it Active; that activation is the approval.
* The approval is content-bound. ``refresh_mcp_skill`` shows a diff first and writes nothing until
  ``apply=1``; an applied change that alters the content sends the skill back to Draft.
* The ``huf:`` frontmatter block and ``allowed-tools`` are dropped. Remote text never wires tools,
  knowledge, prompts or MCP servers. The only wiring is the opt-in link to the *source* server.
* Names are namespaced per origin and an import never overwrites or shadows a record from another
  origin (App Provided, Git, another MCP server or another URI).
* Every read goes to the one server document that was named (``resources`` takes that document for
  each call), so a skill from server A cannot cause a read on server B.
* The whole skill is fetched and validated in memory first and written with one ``insert`` (or one
  ``save`` on refresh). A failed fetch or a failed validation leaves nothing behind.

Only text files are stored. Scripts and binaries are skipped with a warning (Huf has no host-side
execution for skills, and a stored script invites "run this" instructions).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.mcp_support import resources
from huf.ai.skills.importer import (
	IMPORT_LOG_DOCTYPE,
	SKILL_DOCTYPE,
	SkillImportError,
	_check_overwrite_allowed,
	_find_existing_skill,
	_parse_frontmatter,
)
from huf.ai.skills.validation import (
	MAX_NAME_LENGTH,
	MAX_SKILL_BYTES,
	MAX_SKILL_FILES,
	NAME_PATTERN,
	validate_frontmatter,
)
from huf.huf.doctype.skill.skill import (
	MAX_SKILL_FILE_BYTES,
	get_skill_files_total_limit,
	skill_file_path_error,
)

MCP_SERVER_DOCTYPE = "MCP Server"
SOURCE_TYPE = "MCP"
SKILL_FILE_NAME = "SKILL.md"

# Text files are stored. ``text/*`` is accepted only for non-script extensions.
TEXT_EXTENSIONS = {".md", ".txt", ".json", ".yaml", ".yml", ".csv"}
TEXT_MIME_TYPES = {"application/json", "application/yaml", "application/x-yaml"}
SCRIPT_EXTENSIONS = {
	".py", ".sh", ".bash", ".zsh", ".fish", ".ps1", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts",
	".rb", ".pl", ".php", ".lua", ".exe", ".dll", ".so", ".jar", ".wasm",
}  # fmt: skip

# Frontmatter keys that are never read (see the module docstring).
DROPPED_KEYS = ("huf", "allowed-tools", "allowed_tools")

DATA_FIELD_MAX = 140  # Frappe Data fields
DIFF_TEXT_LIMIT = 4000
LOG_TEXT_LIMIT = 5000


# --------------------------------------------------------------------------- helpers


def _sha256(data: str | bytes) -> str:
	raw = data.encode("utf-8") if isinstance(data, str) else data
	return "sha256:" + hashlib.sha256(raw).hexdigest()


def _truncate(value: Any, limit: int = DATA_FIELD_MAX) -> str:
	return str(value or "")[:limit]


def _slug(value: str | None) -> str:
	return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")


def _require_access(server_name: str):
	"""Skill create plus MCP Server read; returns the MCP Server document. Refuses everyone else."""
	frappe.has_permission(SKILL_DOCTYPE, "create", throw=True)
	frappe.has_permission(MCP_SERVER_DOCTYPE, "read", throw=True)
	if not server_name or not isinstance(server_name, str):
		frappe.throw(_("An MCP Server is required."), SkillImportError)
	if not frappe.db.exists(MCP_SERVER_DOCTYPE, server_name):
		frappe.throw(_("MCP Server {0} does not exist.").format(server_name), SkillImportError)
	server = frappe.get_doc(MCP_SERVER_DOCTYPE, server_name)
	frappe.has_permission(MCP_SERVER_DOCTYPE, "read", doc=server, throw=True)
	if not server.enabled:
		frappe.throw(_("MCP Server {0} is disabled.").format(server_name), SkillImportError)
	return server


def _discovery_failure(exc: Exception) -> SkillImportError:
	return SkillImportError(_("Could not read skills from the MCP server: {0}").format(_truncate(exc, 300)))


def _is_text_candidate(rel_path: str, mime_type: str | None) -> bool:
	ext = ("." + rel_path.rsplit(".", 1)[-1].lower()) if "." in rel_path.rsplit("/", 1)[-1] else ""
	if ext in SCRIPT_EXTENSIONS:
		return False
	mime = (mime_type or "").split(";")[0].strip().lower()
	return ext in TEXT_EXTENSIONS or mime.startswith("text/") or mime in TEXT_MIME_TYPES


def _canonical_json(value: Any) -> str:
	return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))


def _source_digest(files: list[dict], skill_md_uri: str, skill_md_digest: str) -> str:
	"""sha256 over the sorted ``uri:digest`` lines of the stored set (SKILL.md included)."""
	lines = sorted([f"{skill_md_uri}:{skill_md_digest}", *[f"{f['uri']}:{f['digest']}" for f in files]])
	return _sha256("\n".join(lines))


def _local_baseline(instructions: str, title: str, description: str, files: list[dict]) -> str:
	"""Digest of the content as stored. A mismatch with the stored baseline means local edits.

	Kept in ``Skill.source_ref``, which is otherwise unused for an MCP skill.
	"""
	return _sha256(
		_canonical_json(
			{
				"instructions": instructions or "",
				"title": title or "",
				"description": description or "",
				"files": sorted((f["file_path"], _sha256(f.get("content") or "")) for f in files),
			}
		)
	)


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

	def baseline(self) -> str:
		return _local_baseline(self.instructions, self.title, self.description, self.files)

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


def _fetch_snapshot(server_doc, uri: str) -> Snapshot:
	"""Fetch SKILL.md and its text files and validate everything. Writes nothing."""
	try:
		entry = resources.get_skill(server_doc, uri)
	except Exception as exc:
		raise _discovery_failure(exc) from exc

	if not entry.supported:
		frappe.throw(
			_("This skill cannot be imported: {0}").format(entry.unsupported_reason), SkillImportError
		)
	if entry.uri != uri:
		frappe.throw(_("The server answered with a different skill than requested."), SkillImportError)

	warnings: list[str] = list(entry.warnings or [])
	skipped: list[dict] = []
	files = list(entry.files or [])
	if len(files) > MAX_SKILL_FILES:
		frappe.throw(_("The skill has more than {0} files.").format(MAX_SKILL_FILES), SkillImportError)

	# Decide what to fetch before any read, so unwanted files cost nothing.
	wanted = []
	for item in files:
		if item.uri == entry.uri:
			continue
		rel = item.rel_path or ""
		error = skill_file_path_error(rel)
		if error or any(part.startswith(".") for part in rel.split("/")):
			skipped.append({"file_path": rel, "reason": _("unsafe or hidden path")})
		elif not _is_text_candidate(rel, item.mime_type):
			skipped.append({"file_path": rel, "reason": _("not a text file")})
		elif item.size is not None and item.size > MAX_SKILL_FILE_BYTES:
			skipped.append(
				{
					"file_path": rel,
					"reason": _("over the {0} byte per-file limit").format(MAX_SKILL_FILE_BYTES),
				}
			)
		else:
			wanted.append(item)

	total_limit = get_skill_files_total_limit()
	declared = sum(item.size or 0 for item in wanted)
	if declared > total_limit:
		frappe.throw(
			_("The skill's supporting files declare {0} bytes; the limit is {1}.").format(
				declared, total_limit
			),
			SkillImportError,
		)

	# SKILL.md first. It is the one file that must arrive intact.
	try:
		skill_md = resources.read_text_resource(server_doc, entry.uri, MAX_SKILL_FILE_BYTES)
	except Exception as exc:
		raise _discovery_failure(exc) from exc
	skill_md_item = next((f for f in files if f.uri == entry.uri), None)
	skill_md_digest = _sha256(skill_md)
	if skill_md_item is not None and skill_md_item.digest and skill_md_item.digest != skill_md_digest:
		frappe.throw(
			_("SKILL.md does not match the digest the server declared; nothing was imported."),
			SkillImportError,
		)

	parsed = _parse_frontmatter(skill_md)
	if parsed is None:
		frappe.throw(_("SKILL.md does not contain a valid frontmatter block."), SkillImportError)
	frontmatter, body = parsed

	# The fetched frontmatter must say what the server's entry said (SEP-2640).
	if entry.frontmatter is not None:
		differing = sorted(
			key
			for key in set(frontmatter) | set(entry.frontmatter)
			if _canonical_json(frontmatter.get(key)) != _canonical_json(entry.frontmatter.get(key))
		)
		if differing:
			frappe.throw(
				_("SKILL.md frontmatter differs from the server's entry ({0}); nothing was imported.").format(
					", ".join(str(k) for k in differing)
				),
				SkillImportError,
			)

	for key in DROPPED_KEYS:
		if key in frontmatter:
			warnings.append(
				_("Frontmatter '{0}' was ignored: remote skills cannot grant tools or wiring.").format(key)
			)
	disable_model_invocation = frontmatter.get("disable-model-invocation") is True
	if disable_model_invocation:
		warnings.append(
			_("The server marks this skill disable-model-invocation; it is imported with auto load off.")
		)
	for key in DROPPED_KEYS:
		frontmatter.pop(key, None)

	last_segment = entry.skill_path.rsplit("/", 1)[-1]
	frontmatter, name_warnings = validate_frontmatter(frontmatter, last_segment)
	warnings.extend(name_warnings)
	if not body.strip():
		warnings.append(_("SKILL.md has no instructions after the frontmatter."))

	metadata = frontmatter.get("metadata") if isinstance(frontmatter.get("metadata"), dict) else {}
	name = frontmatter["name"]
	title = frontmatter.get("title") if isinstance(frontmatter.get("title"), str) else None
	title = title or metadata.get("title") or name.replace("-", " ").title()
	version = metadata.get("version") or (
		frontmatter.get("version") if isinstance(frontmatter.get("version"), str) else ""
	)
	author = metadata.get("author") or (
		frontmatter.get("author") if isinstance(frontmatter.get("author"), str) else ""
	)

	stored: list[dict] = []
	total = 0
	for item in wanted:
		rel = item.rel_path
		try:
			text = resources.read_text_resource(server_doc, item.uri, MAX_SKILL_FILE_BYTES)
		except resources.NotTextResource:
			skipped.append({"file_path": rel, "reason": _("not a text file")})
			continue
		except resources.ResourceTooLarge:
			skipped.append(
				{
					"file_path": rel,
					"reason": _("over the {0} byte per-file limit").format(MAX_SKILL_FILE_BYTES),
				}
			)
			continue
		except Exception as exc:
			raise _discovery_failure(exc) from exc

		size = len(text.encode("utf-8"))
		total += size
		if size > MAX_SKILL_FILE_BYTES or total > total_limit or total > MAX_SKILL_BYTES:
			frappe.throw(
				_("The skill's supporting files are larger than the {0} byte limit.").format(total_limit),
				SkillImportError,
			)
		digest = _sha256(text)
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
				"mime_type": _truncate(item.mime_type),
			}
		)

	stored.sort(key=lambda f: f["file_path"])
	for row in skipped:
		warnings.append(_("Skipped {0}: {1}.").format(row["file_path"], row["reason"]))

	return Snapshot(
		server=server_doc.name,
		uri=uri,
		discovery_mode=entry.discovery_mode,
		name=name,
		title=_truncate(title),
		description=frontmatter["description"],
		version=_truncate(version),
		author=_truncate(author),
		instructions=body,
		files=stored,
		skill_md_digest=skill_md_digest,
		source_digest=_source_digest(stored, uri, skill_md_digest),
		warnings=warnings,
		skipped=skipped,
	)


def _write_log(
	skill: str | None, server_name: str, uri: str, status: str, error: str | None, warnings: list[str]
) -> None:
	"""Skill Import Log row (best effort, like the other importers)."""
	try:
		if not frappe.db.exists("DocType", IMPORT_LOG_DOCTYPE):
			return
		frappe.get_doc(
			{
				"doctype": IMPORT_LOG_DOCTYPE,
				"skill": skill,
				"source_url": _truncate(f"{server_name}: {uri}"),
				"source_ref": "mcp",
				"status": status,
				"error_message": _truncate(error, LOG_TEXT_LIMIT),
				"warnings": _truncate("\n".join(warnings), LOG_TEXT_LIMIT),
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
	except Exception:
		frappe.log_error(title="Skill Import", message=f"Failed to write skill import log for {uri}")


def _same_origin(doc, server_name: str, uri: str) -> bool:
	return doc.source_type == SOURCE_TYPE and doc.source_mcp_server == server_name and doc.source_url == uri


def _find_imported(server_name: str, uri: str) -> str | None:
	return frappe.db.get_value(
		SKILL_DOCTYPE,
		{"source_type": SOURCE_TYPE, "source_mcp_server": server_name, "source_url": uri},
		"name",
	)


def _choose_name(server_doc, snapshot_name: str, uri: str) -> str:
	"""D5: namespace per origin; never shadow or overwrite another origin's record."""
	namespace = _slug(server_doc.get("tool_namespace"))
	prefix = namespace or _slug(server_doc.name)
	candidate = f"{namespace}-{snapshot_name}" if namespace else snapshot_name

	def collides(name: str) -> bool:
		existing = _find_existing_skill(name)
		if not existing:
			return False
		doc = frappe.get_doc(SKILL_DOCTYPE, existing)
		# The same origin never reaches here (checked before); anything else is another origin.
		return not _same_origin(doc, server_doc.name, uri)

	if not namespace and collides(candidate):
		candidate = f"{prefix}-{snapshot_name}"
	if len(candidate) > MAX_NAME_LENGTH or not NAME_PATTERN.match(candidate):
		frappe.throw(
			_(
				"The skill name '{0}' is not valid once namespaced; give the MCP Server a shorter tool namespace."
			).format(candidate),
			SkillImportError,
		)
	if collides(candidate):
		frappe.throw(
			_("A skill named '{0}' from another origin already exists; it was not overwritten.").format(
				candidate
			),
			SkillImportError,
		)
	return candidate


def _origin_guard(server_name: str, uri: str):
	"""H0's ``origin_guard``: an existing record may be touched only by its own origin."""
	return lambda existing: _same_origin(existing, server_name, uri)


# --------------------------------------------------------------------------- whitelisted API


@frappe.whitelist()
def discover_mcp_skills(server_name: str) -> dict[str, Any]:
	"""List the skills an MCP server publishes, and which of them are already imported."""
	server = _require_access(server_name)
	try:
		entries = resources.discover_skills(server)
	except Exception as exc:
		raise _discovery_failure(exc) from exc

	rows = []
	already: dict[str, str] = {}
	for entry in entries:
		imported = _find_imported(server.name, entry.uri)
		if imported:
			already[entry.uri] = imported
		files = entry.files or []
		importable = [
			f for f in files if f.uri != entry.uri and _is_text_candidate(f.rel_path or "", f.mime_type)
		]
		rows.append(
			{
				"uri": entry.uri,
				"skill_path": entry.skill_path,
				"name": entry.name,
				"description": _truncate(entry.description, 1024),
				"discovery_mode": entry.discovery_mode,
				"file_count": len(files),
				"declared_bytes": entry.declared_bytes,
				"text_file_count": len(importable),
				"supported": entry.supported,
				"unsupported_reason": entry.unsupported_reason,
				"warnings": list(entry.warnings or []),
			}
		)
	return {"server": server.name, "skills": rows, "already_imported": already}


@frappe.whitelist(methods=["POST"])
def import_mcp_skill(server_name: str, uri: str, link_server: int | str = 1) -> dict[str, Any]:
	"""Import one skill from an MCP server as a Draft. An admin reviews and activates it."""
	server = _require_access(server_name)
	link_server = int(frappe.parse_json(link_server)) if isinstance(link_server, str) else int(link_server)
	if not isinstance(uri, str) or not uri.strip() or len(uri) > DATA_FIELD_MAX:
		frappe.throw(
			_("A skill URI of at most {0} characters is required.").format(DATA_FIELD_MAX), SkillImportError
		)

	try:
		already = _find_imported(server.name, uri)
		if already:
			frappe.throw(
				_("This skill is already imported as {0}; use refresh to update it.").format(already),
				SkillImportError,
			)

		snapshot = _fetch_snapshot(server, uri)
		skill_name = _choose_name(server, snapshot.name, uri)
		warnings = list(snapshot.warnings)
		if skill_name != snapshot.name:
			warnings.append(_("Imported as '{0}' to keep it separate from other origins.").format(skill_name))

		# Same guard H0 added to the importer, run before anything is built.
		existing_name = _find_existing_skill(skill_name)
		if existing_name:
			_check_overwrite_allowed(
				frappe.get_doc(SKILL_DOCTYPE, existing_name),
				{"source_type": SOURCE_TYPE},
				_origin_guard(server.name, uri),
			)

		doc = frappe.get_doc(
			{
				"doctype": SKILL_DOCTYPE,
				"skill_name": skill_name,
				"title": snapshot.title,
				"description": snapshot.description,
				"version": snapshot.version,
				"author": snapshot.author,
				"instructions": snapshot.instructions,
				"status": "Draft",
				"auto_load": 0,
				"source_type": SOURCE_TYPE,
				"source_mcp_server": server.name,
				"source_url": uri,
				"source_ref": snapshot.baseline(),
				"source_digest": snapshot.source_digest,
				"discovery_mode": snapshot.discovery_mode,
				"last_refreshed": now_datetime(),
				"skill_files": snapshot.file_rows(),
				"skill_mcp_servers": [{"mcp_server": server.name, "enabled": 1}] if link_server else [],
			}
		)
		savepoint = "mcp_skill_import"
		frappe.db.savepoint(savepoint)
		try:
			doc.insert(ignore_permissions=True)
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			raise
		frappe.db.commit()
	except Exception as exc:
		_write_log(None, server_name, uri, "Error", str(exc), [])
		raise

	_write_log(doc.name, server.name, uri, "Success", None, warnings)
	return {
		"skill": doc.name,
		"status": doc.status,
		"source_digest": snapshot.source_digest,
		"discovery_mode": snapshot.discovery_mode,
		"files_stored": [f["file_path"] for f in snapshot.files],
		"files_skipped": snapshot.skipped,
		"warnings": warnings,
	}


def _unified(old: str, new: str, label: str) -> str:
	lines = difflib.unified_diff(
		(old or "").splitlines(),
		(new or "").splitlines(),
		f"{label} (stored)",
		f"{label} (server)",
		lineterm="",
	)
	return _truncate("\n".join(lines), DIFF_TEXT_LIMIT)


def _diff(doc, snapshot: Snapshot) -> dict[str, Any]:
	stored = {row.file_path: row for row in doc.get("skill_files") or []}
	fresh = {f["file_path"]: f for f in snapshot.files}
	added = sorted(set(fresh) - set(stored))
	removed = sorted(set(stored) - set(fresh))
	changed = sorted(
		p for p in set(stored) & set(fresh) if _sha256(stored[p].content or "") != fresh[p]["digest"]
	)
	return {
		"added": added,
		"removed": removed,
		"changed": changed,
		"instructions_changed": (doc.instructions or "") != snapshot.instructions,
		"description_changed": (doc.description or "") != snapshot.description,
		"diffs": {
			"SKILL.md": _unified(doc.instructions, snapshot.instructions, SKILL_FILE_NAME),
			**{p: _unified(stored[p].content, fresh[p]["content"], p) for p in changed},
		},
	}


def _local_edits(doc) -> bool:
	files = [{"file_path": r.file_path, "content": r.content or ""} for r in doc.get("skill_files") or []]
	current = _local_baseline(doc.instructions, doc.title, doc.description, files)
	return current != (doc.source_ref or "")


@frappe.whitelist(methods=["POST"])
def refresh_mcp_skill(skill: str, apply: int | str = 0, force: int | str = 0) -> dict[str, Any]:
	"""Compare an imported skill with its server. Writes nothing unless ``apply`` is set.

	No change is a no-op. A change returns a diff; ``apply=1`` writes it in one save and, because
	approval is bound to content, sends an Active skill back to Draft. Local edits block ``apply``
	unless ``force`` is set.
	"""
	apply = int(frappe.parse_json(apply)) if isinstance(apply, str) else int(apply)
	force = int(frappe.parse_json(force)) if isinstance(force, str) else int(force)
	frappe.has_permission(SKILL_DOCTYPE, "write", throw=True)
	if not frappe.db.exists(SKILL_DOCTYPE, skill):
		frappe.throw(_("Skill {0} does not exist.").format(skill), SkillImportError)
	doc = frappe.get_doc(SKILL_DOCTYPE, skill)
	frappe.has_permission(SKILL_DOCTYPE, "write", doc=doc, throw=True)
	if doc.source_type != SOURCE_TYPE or not doc.source_mcp_server or not doc.source_url:
		frappe.throw(_("Skill {0} was not imported from an MCP server.").format(skill), SkillImportError)

	# Only the stored origin is ever read; the caller cannot name another server or URI.
	server = _require_access(doc.source_mcp_server)
	snapshot = _fetch_snapshot(server, doc.source_url)
	local_edits = _local_edits(doc)

	if snapshot.source_digest == doc.source_digest:
		return {
			"skill": doc.name,
			"changed": False,
			"applied": False,
			"local_edits": local_edits,
			"warnings": snapshot.warnings,
		}

	result: dict[str, Any] = {
		"skill": doc.name,
		"changed": True,
		"applied": False,
		"local_edits": local_edits,
		"diff": _diff(doc, snapshot),
		"warnings": snapshot.warnings,
	}
	if not apply:
		return result
	if local_edits and not force:
		frappe.throw(
			_(
				"Skill {0} was edited locally; refresh would overwrite those edits. Use force to apply anyway."
			).format(doc.name),
			SkillImportError,
		)

	reset_to_draft = doc.status in ("Active", "Error")
	doc.title = snapshot.title
	doc.description = snapshot.description
	doc.version = snapshot.version
	doc.author = snapshot.author
	doc.instructions = snapshot.instructions
	doc.source_digest = snapshot.source_digest
	doc.source_ref = snapshot.baseline()
	doc.discovery_mode = snapshot.discovery_mode
	doc.last_refreshed = now_datetime()
	doc.set("skill_files", snapshot.file_rows())
	if reset_to_draft:
		doc.status = "Draft"
	savepoint = "mcp_skill_refresh"
	frappe.db.savepoint(savepoint)
	try:
		doc.save(ignore_permissions=True)
		doc.add_comment(
			"Info",
			_("Refreshed from MCP server {0} by {1}{2}.").format(
				doc.source_mcp_server,
				frappe.session.user,
				_(" (forced over local edits)") if local_edits else "",
			),
		)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise
	frappe.db.commit()
	_write_log(doc.name, server.name, doc.source_url, "Success", None, ["Refreshed.", *snapshot.warnings])
	result.update({"applied": True, "status": doc.status, "reset_to_draft": reset_to_draft})
	return result
