# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html

from huf.ai.skills.app_folders.guard import enforce_read_only, remember_deletion, sync_scan_mark
from huf.ai.skills.publishing.validate import sync_conversion_flags, validate_publish

_SLUG_MAX = 100

# Supporting-file limits. The per-file cap and row cap match the MCP skills
# spec and Frappe Flow; the total is a site-level safety cap.
MAX_SKILL_FILE_BYTES = 256 * 1024
MAX_SKILL_FILE_ROWS = 512
DEFAULT_MAX_SKILL_TOTAL_BYTES = 4 * 1024 * 1024
SKILL_MAX_BYTES_CONF_KEY = "huf_mcp_skill_max_bytes"


def slugify_skill_title(title: str | None) -> str:
	"""Lower-case snake_case slug of a title; falls back to ``skill``."""
	slug = re.sub(r"[^a-z0-9]+", "_", (title or "").lower()).strip("_")
	return slug[:_SLUG_MAX].strip("_") or "skill"


def make_unique_skill_name(title: str | None, exists) -> str:
	"""Derive a skill_name from ``title`` that ``exists(name)`` reports as free."""
	base = slugify_skill_title(title)
	candidate = base
	counter = 2
	while exists(candidate):
		suffix = f"_{counter}"
		candidate = f"{base[: _SLUG_MAX - len(suffix)]}{suffix}"
		counter += 1
	return candidate


def skill_file_path_error(path: str) -> str | None:
	"""Return why ``path`` is not a valid supporting-file path, or None if it is."""
	if not path or path != path.strip():
		return _("path is empty or has surrounding whitespace")
	if "\\" in path:
		return _("use forward slashes (POSIX paths)")
	if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
		return _("path contains control characters")
	if path.startswith("/") or re.match(r"^[A-Za-z]:", path):
		return _("path must be relative")
	parts = path.split("/")
	if any(part == "" for part in parts):
		return _("path has an empty segment")
	if any(part in (".", "..") for part in parts):
		return _("path must not contain '.' or '..' segments")
	if any(part.startswith(".") for part in parts):
		return _("path must not have hidden segments (names starting with '.')")
	if path.lower() == "skill.md":
		return _("SKILL.md is stored in Instructions, not as a supporting file")
	return None


def get_skill_files_total_limit() -> int:
	"""Total supporting-file bytes allowed per skill (site config, default 4 MiB)."""
	raw = frappe.conf.get(SKILL_MAX_BYTES_CONF_KEY)
	try:
		value = int(raw)
	except (TypeError, ValueError):
		return DEFAULT_MAX_SKILL_TOTAL_BYTES
	return value if value > 0 else DEFAULT_MAX_SKILL_TOTAL_BYTES


class Skill(Document):
	def before_insert(self):
		# Runs before autoname (field:skill_name). Explicit names from import,
		# hooks or the API are respected; only a missing one is derived.
		if not (self.skill_name or "").strip():
			self.skill_name = make_unique_skill_name(self.title, lambda name: frappe.db.exists("Skill", name))

	def validate(self):
		if self.source_type == "App Provided" and not self.provider_app:
			frappe.throw(_("Provider App is required for App Provided skills."))
		if self.source_type == "MCP" and not self.source_mcp_server:
			frappe.throw(_("Source MCP Server is required for MCP skills."))
		self.validate_source_type_change()
		sync_conversion_flags(self)
		sync_scan_mark(self)
		enforce_read_only(self)
		self.validate_skill_files()
		validate_publish(self)

	def validate_source_type_change(self):
		"""Keep MCP skills labelled as MCP while they still carry remote content.

		Switching the type away would drop the untrusted-content treatment of the remote
		instructions and files. To convert a skill to a local one, clear the source MCP
		server and the supporting files in the same save.
		"""
		before = self.get_doc_before_save()
		if before is None or before.source_type != "MCP" or self.source_type == "MCP":
			return
		if self.source_mcp_server or self.get("skill_files"):
			frappe.throw(
				_(
					"This skill was imported from an MCP server. Clear the source MCP server and the "
					"supporting files before changing its source type."
				)
			)

	def validate_skill_files(self):
		rows = self.get("skill_files") or []
		if len(rows) > MAX_SKILL_FILE_ROWS:
			frappe.throw(
				_("A skill can have at most {0} supporting files ({1} given).").format(
					MAX_SKILL_FILE_ROWS, len(rows)
				)
			)

		seen: set[str] = set()
		total = 0
		for row in rows:
			path = row.file_path or ""
			error = skill_file_path_error(path)
			if error:
				frappe.throw(
					_("Row #{0}: invalid file path {1}: {2}").format(
						row.idx, frappe.bold(escape_html(path)), error
					)
				)
			if path in seen:
				frappe.throw(_("Row #{0}: duplicate file path {1}.").format(row.idx, frappe.bold(path)))
			seen.add(path)

			# Measure the stored text rather than trusting a caller-supplied size.
			size = len((row.content or "").encode("utf-8"))
			if size > MAX_SKILL_FILE_BYTES:
				frappe.throw(
					_("Row #{0}: {1} is {2} bytes, over the {3} byte per-file limit.").format(
						row.idx, frappe.bold(path), size, MAX_SKILL_FILE_BYTES
					)
				)
			row.size = size
			total += size

		limit = get_skill_files_total_limit()
		if total > limit:
			frappe.throw(
				_("Supporting files total {0} bytes, over the {1} byte limit ({2} in site config).").format(
					total, limit, SKILL_MAX_BYTES_CONF_KEY
				)
			)

	def on_trash(self):
		attached_agents = frappe.get_all(
			"Agent Skill",
			filters={"skill": self.name},
			pluck="parent",
		)
		if attached_agents:
			frappe.throw(
				_("Cannot delete skill {0}: attached to {1} agent(s): {2}").format(
					frappe.bold(self.name),
					len(attached_agents),
					", ".join(attached_agents[:5]),
				)
			)

		# Skill Import Log is a historical audit trail, not a real dependency —
		# safe to unlink so it never blocks deleting the skill it logged.
		frappe.db.delete("Skill Import Log", {"skill": self.name})
		remember_deletion(self)
