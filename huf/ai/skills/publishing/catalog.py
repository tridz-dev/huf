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

from huf.ai.external import audit
from huf.ai.external.capabilities import _client_allowed, caller_client
from huf.ai.skills.publishing.frontmatter import published_name, split_skill_md, validate_frontmatter
from huf.ai.skills.publishing.render import frontmatter_of, render_skill_md
from huf.ai.skills.publishing.validate import is_converted, publish_blockers

FEATURE_FLAG = "huf_mcp_publish_skills"
SKILLS_EXTENSION = "io.modelcontextprotocol/skills"
SCHEME_PREFIX = "skill://"
AUTHORITY = "huf-site"
SKILL_MD = "SKILL.md"
MAX_FILES = 512
MAX_BYTES = 16 * 1024 * 1024
CACHE_TTL = 300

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
	if not isinstance(uri, str) or not (uri == root or uri.startswith(root + "/")):
		raise UnknownSkillResource("Invalid skill URI")
	rest = uri[len(root) :].removeprefix("/")
	if not rest:
		return "", ""
	if any(ch in rest for ch in "?#\\\x00") or len(rest) > 2048:
		raise UnknownSkillResource("Invalid skill URI")
	parts = []
	for segment in rest.split("/"):
		decoded = unquote(segment, errors="strict") if segment else ""
		if (
			not decoded
			or decoded in (".", "..")
			or decoded.startswith(".")
			or "/" in decoded
			or any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded)
			or quote(decoded, safe="") != segment
		):
			raise UnknownSkillResource("Invalid skill URI")
		parts.append(decoded)
	return parts[0], "/".join(parts[1:])


def mime_type(rel: str) -> str:
	if rel.lower().endswith(".md"):
		return "text/markdown"
	return mimetypes.guess_type(rel)[0] or "text/plain"


# ---------------------------------------------------------------------------- visibility
def _log(event: str, **detail) -> None:
	audit.emit(event, None, **detail)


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
			_log("skill_skipped", skill=row.name, reason="publish rules: " + "; ".join(blockers)[:300])
			continue
		row.published_name = published_name(row.skill_name)
		servable.append(row)
	counts: dict[str, int] = {}
	for row in servable:
		counts[row.published_name] = counts.get(row.published_name, 0) + 1
	for name, count in counts.items():
		if count > 1:
			_log("skill_skipped", skill=name, reason=f"{count} published skills share this name; none served")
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
			_log("skill_skipped", skill=row.name, reason=f"frontmatter: {error}"[:300])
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
	if len(files) > MAX_FILES or sum(len(content) for content in files.values()) > MAX_BYTES:
		return {}, "over the 512 file or 16 MiB limit"
	return files, None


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
		_log("skill_skipped", skill=skill.doc_name, reason=problem)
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


def read_text(skill: PublishedSkill, rel: str) -> str:
	"""Exact text of one file of ``skill``; raises ``UnknownSkillResource`` when there is none.

	A digest that no longer matches the cached table drops the table so the next listing is correct."""
	files, problem = build_files(frappe.get_doc("Skill", skill.doc_name))
	if problem or rel not in files:
		raise UnknownSkillResource("Unknown skill resource")
	cached = frappe.cache.get_value(_cache_key(skill), expires=True)
	if cached is not None and cached.get(rel) != [sha256_digest(files[rel]), len(files[rel])]:
		frappe.cache.delete_value(_cache_key(skill))
	return files[rel].decode("utf-8")
