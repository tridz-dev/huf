# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""The skills the MCP endpoint serves, and the SEP-2640 entry for each.

Visibility is recomputed on every request (``visible_skills``), never read from a cache. A flag on the
record is not trusted on its own: the status, the publish switch, the source type, the converted-skill
confirmation, the publish blockers, the calling client and the user's Skill read permission are all
checked again each time. Only ``{uri: (digest, size)}`` is cached, keyed by ``(skill, modified)``.
"""

from __future__ import annotations

import hashlib
import mimetypes
from dataclasses import dataclass
from posixpath import dirname
from urllib.parse import quote, unquote

import frappe
import yaml

from huf.ai.external import audit
from huf.ai.external.capabilities import _client_allowed, caller_client
from huf.ai.skills.publishing import limits
from huf.ai.skills.publishing.frontmatter import published_name, split_skill_md, validate_frontmatter
from huf.ai.skills.publishing.render import frontmatter_of, render_skill_md
from huf.ai.skills.publishing.validate import is_converted, publish_blockers

FEATURE_FLAG = "huf_mcp_publish_skills"
SKILLS_EXTENSION = "io.modelcontextprotocol/skills"
SCHEME_PREFIX = "skill://"
AUTHORITY = "huf-site"
SKILL_MD = "SKILL.md"
MAX_FILES = limits.MAX_SERVED_FILES  # kept for callers; the limit itself lives in ``limits``
MAX_BYTES = limits.MAX_SERVED_BYTES
CACHE_TTL = 300
INVALID_URI = "Invalid skill URI"
LOG_ONCE_TTL = 3600  # a skipped skill is written to the audit log at most once per this many seconds

SKILL_FIELDS = (
	"name",
	"skill_name",
	"title",
	"skill_category",
	"description",
	"version",
	"author",
	"license",
	"compatibility",
	"allowed_tools",
	"skill_metadata",
	"source_type",
	"status",
	"publish_over_mcp",
	"files_incomplete",
	"converted_from_mcp",
	"local_baseline",
	"confirm_publish_converted",
	"converted_instructions_digest",
	"modified",
)


class UnknownSkillResource(LookupError):  # answered as JSON-RPC -32602
	"""The URI is malformed, or names something that does not exist or is not visible to the caller."""


@dataclass(frozen=True)
class PublishedSkill:
	doc_name: str
	name: str
	modified: str
	frontmatter: dict

	@property
	def uri(self) -> str:
		return resource_uri(self.name, SKILL_MD)


def skills_enabled() -> bool:
	return bool(frappe.conf.get(FEATURE_FLAG))


def resource_uri(name: str, rel: str = "") -> str:
	return f"{SCHEME_PREFIX}{AUTHORITY}/{name}" + (f"/{quote(rel, safe='/')}" if rel else "")


def parse_uri(uri) -> tuple[str, str]:
	"""``(published name, relative path)`` of a canonical ``skill://huf-site/...`` URI.

	The path is "" for a skill root; ``("", "")`` is the namespace root. Anything non-canonical (query,
	fragment, empty, ``.``, ``..`` or hidden segment, NUL, other authority, odd percent-encoding) raises
	``UnknownSkillResource``."""
	root = f"{SCHEME_PREFIX}{AUTHORITY}"
	if not isinstance(uri, str) or len(uri) > 4096 or not (uri == root or uri.startswith(root + "/")):
		raise UnknownSkillResource(INVALID_URI)
	rest = uri[len(root) :].removeprefix("/")
	if not rest:
		return "", ""
	# A canonical URI is pure ASCII (every other character is percent-encoded), so a raw non-ASCII
	# character, a lone surrogate included, is never canonical.
	if not rest.isascii() or any(ch in rest for ch in "?#\\\x00") or len(rest) > 2048:
		raise UnknownSkillResource(INVALID_URI)
	parts = []
	for segment in rest.split("/"):
		try:
			decoded = unquote(segment, errors="strict") if segment else ""
			canonical = quote(decoded, safe="") == segment
		except (UnicodeError, ValueError):  # %FF, %C0%AE, a lone continuation byte, ...
			raise UnknownSkillResource(INVALID_URI) from None
		if (
			not decoded
			or decoded in (".", "..")
			or decoded.startswith(".")
			or "/" in decoded
			or any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded)
			or not canonical
		):
			raise UnknownSkillResource(INVALID_URI)
		parts.append(decoded)
	return parts[0], "/".join(parts[1:])


def mime_type(rel: str) -> str:
	if rel.lower().endswith(".md"):
		return "text/markdown"
	return mimetypes.guess_type(rel)[0] or "text/plain"


# ---------------------------------------------------------------------------- visibility
def _log_skipped(skill: str, modified, reason: str) -> None:
	"""Write ``skill_skipped`` at most once per ``(skill, modified)`` per hour.

	The catalog is recomputed on every request, so an unservable skill would otherwise add a line to
	the audit log for every call any client makes. The marker is a site-scoped cache entry; editing
	the skill changes ``modified`` and so reports it again."""
	key = f"huf:skills-skip:v1:{hashlib.sha1(f'{skill}|{modified}'.encode()).hexdigest()}"
	try:
		if frappe.cache.get_value(key, expires=True):
			return
		frappe.cache.set_value(key, 1, expires_in_sec=LOG_ONCE_TTL)
	except Exception:  # noqa: BLE001 - a cache outage must not turn into a failed request
		pass
	audit.emit("skill_skipped", None, skill=skill, reason=reason[:300])


def _servable_rows() -> list[dict]:
	"""Skill rows that pass every check that does not depend on the caller (flag, status, source,
	publish blockers), with duplicate published names removed (neither is served)."""
	if not skills_enabled():
		return []
	rows = frappe.get_all(
		"Skill",
		filters={"publish_over_mcp": 1, "status": "Active", "source_type": ["!=", "MCP"]},
		fields=list(SKILL_FIELDS),
		limit_page_length=0,
	)
	servable: list[dict] = []
	for row in rows:
		row = frappe._dict(row)
		if row.source_type == "MCP" or row.status != "Active" or not row.publish_over_mcp:
			continue
		if is_converted(row):
			row.instructions = frappe.db.get_value("Skill", row.name, "instructions") or ""
		blockers = publish_blockers(row, check_unique=False)
		if blockers:
			_log_skipped(row.name, row.modified, "publish rules: " + "; ".join(blockers))
			continue
		row.published_name = published_name(row.skill_name)
		servable.append(row)
	counts: dict[str, int] = {}
	for row in servable:
		counts[row.published_name] = counts.get(row.published_name, 0) + 1
	for name, count in counts.items():
		if count > 1:
			stamp = "|".join(sorted(str(row.modified) for row in servable if row.published_name == name))
			_log_skipped(name, stamp, f"{count} published skills share this name; none served")
	return [row for row in servable if counts[row.published_name] == 1]


def visible_skills(context, only_name: str | None = None) -> dict[str, PublishedSkill]:
	"""Skills ``context`` may see, keyed by published name. Runs on every request."""
	rows = [row for row in _servable_rows() if only_name in (None, row.published_name)]
	if not rows:
		return {}
	client = caller_client(context)
	if not client:
		return {}
	allowed = frappe.get_all(
		"MCP Capability Client",
		filters={
			"parenttype": "Skill",
			"parentfield": "published_clients",
			"parent": ["in", [row.name for row in rows]],
		},
		fields=["parent", "client_type", "client_ref"],
		limit_page_length=0,
	)
	listed: dict[str, list] = {}
	for entry in allowed:
		listed.setdefault(entry.parent, []).append(frappe._dict(entry))
	user = getattr(context, "user", None)
	visible: dict[str, PublishedSkill] = {}
	for row in rows:
		if not _client_allowed(frappe._dict(clients=listed.get(row.name, [])), client):
			continue
		if not frappe.has_permission("Skill", "read", doc=row.name, user=user):
			continue
		frontmatter = frontmatter_of(row)
		try:
			validate_frontmatter(frontmatter, row.published_name)
		except ValueError as error:
			_log_skipped(row.name, row.modified, f"frontmatter: {error}")
			continue
		visible[row.published_name] = PublishedSkill(
			row.name, row.published_name, str(row.modified), frontmatter
		)
	return visible


# ---------------------------------------------------------------------------- files and digests
def sha256_digest(content: bytes) -> str:
	return "sha256:" + hashlib.sha256(content).hexdigest()


def build_files(doc) -> tuple[dict[str, bytes], str | None]:
	"""``({relative path: exact bytes served}, problem)`` for a Skill document. SKILL.md is rendered;
	the other files are the Skill File rows."""
	try:
		return _build_files(doc)
	except (UnicodeError, ValueError, yaml.YAMLError):  # text that cannot be encoded or rendered
		return {}, "the text cannot be encoded or rendered"


def _build_files(doc) -> tuple[dict[str, bytes], str | None]:
	from huf.huf.doctype.skill.skill import skill_file_path_error

	text, frontmatter = render_skill_md(doc)
	try:
		if split_skill_md(text)[0] != frontmatter:
			return {}, "the rendered frontmatter does not round-trip"
	except ValueError as error:
		return {}, str(error)
	files = {SKILL_MD: text.encode("utf-8")}
	for row in doc.get("skill_files") or []:
		path = row.file_path or ""
		if skill_file_path_error(path) or path in files:
			return {}, f"unusable file path {path[:80]!r}"
		files[path] = (row.content or "").encode("utf-8")
	for path in files:
		parent = dirname(path)
		while parent:
			if parent in files:
				return {}, f"{parent!r} is both a file and a directory"
			parent = dirname(parent)
	problem = limits.served_limit_problem(len(files), sum(len(content) for content in files.values()))
	return ({}, problem) if problem else (files, None)


def _cache_key(skill: PublishedSkill) -> str:
	return f"huf:skills-pub:v1:{skill.doc_name}:{skill.modified}"


def resource_table(skill: PublishedSkill) -> dict[str, tuple[str, int]]:
	"""``{relative path: (digest, size)}`` for every file of ``skill``, SKILL.md included; empty when
	the skill cannot be served. Cached for 300 s per ``(skill, modified)``."""
	key = _cache_key(skill)
	cached = frappe.cache.get_value(key, expires=True)
	if cached is not None:
		return {path: (digest, size) for path, (digest, size) in cached.items()}
	files, problem = build_files(frappe.get_doc("Skill", skill.doc_name))
	if problem:
		_log_skipped(skill.doc_name, skill.modified, problem)
	table = {path: (sha256_digest(data), len(data)) for path, data in files.items()}
	frappe.cache.set_value(key, {p: list(v) for p, v in table.items()}, expires_in_sec=CACHE_TTL)
	return table


def entry(skill: PublishedSkill) -> dict | None:
	"""The ``skills/list`` entry, or None when the skill cannot be served."""
	table = resource_table(skill)
	if not table:
		return None
	return {
		"uri": skill.uri,
		"frontmatter": skill.frontmatter,
		"resources": [
			{"uri": resource_uri(skill.name, path), "digest": digest, "size": size}
			for path, (digest, size) in sorted(table.items(), key=lambda item: item[0].split("/"))
		],
	}


def _row_text(doc_name: str, rel: str) -> str | None:
	"""Text of one Skill File row (a single query, no rendering), or None when there is no such row."""
	return frappe.db.get_value(
		"Skill File", {"parent": doc_name, "parenttype": "Skill", "file_path": rel}, "content"
	)


def read_text(skill: PublishedSkill, rel: str) -> str:
	"""Exact text of one file of ``skill``; raises ``UnknownSkillResource`` when there is none.

	The cached table (per skill and ``modified``, site scoped) says what the skill serves, so reading
	a supporting file takes one row, not a rebuild of the whole skill. A row whose digest no longer
	matches the table, or any SKILL.md read, is built from the document; a mismatch also drops the
	table so the next listing is correct."""
	table = resource_table(skill)
	if rel not in table:
		raise UnknownSkillResource("Unknown skill resource")
	if rel != SKILL_MD:
		text = _row_text(skill.doc_name, rel)
		if text is not None:
			data = text.encode("utf-8")
			if table[rel] == (sha256_digest(data), len(data)):
				return text
	files, problem = build_files(frappe.get_doc("Skill", skill.doc_name))
	if problem or rel not in files:
		frappe.cache.delete_value(_cache_key(skill))
		raise UnknownSkillResource("Unknown skill resource")
	if table[rel] != (sha256_digest(files[rel]), len(files[rel])):
		frappe.cache.delete_value(_cache_key(skill))
	return files[rel].decode("utf-8")
