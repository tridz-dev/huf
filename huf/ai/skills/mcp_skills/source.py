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

The fetch is one MCP session with an overall deadline (``snapshot``); the diff and the
local-edit baseline live in ``diff``. This module holds the whitelisted entry points, the
access checks and the naming and origin rules.
"""

from __future__ import annotations

import re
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
)
from huf.ai.skills.mcp_skills.diff import (
	BASELINE_MATCH,
	BASELINE_UNKNOWN,
	baseline_state,
	diff,
	local_edits,
	reconcile_stored,
	truncate,
)
from huf.ai.skills.mcp_skills.snapshot import (
	DATA_FIELD_MAX,
	discovery_failure,
	fetch_snapshot,
	is_text_candidate,
)
from huf.ai.skills.validation import MAX_NAME_LENGTH, NAME_PATTERN

MCP_SERVER_DOCTYPE = "MCP Server"
SOURCE_TYPE = "MCP"
LOG_TEXT_LIMIT = 5000

_local_edits = local_edits  # the name callers and tests have always used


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
				"source_url": truncate(f"{server_name}: {uri}"),
				"source_ref": "mcp",
				"status": status,
				"error_message": truncate(error, LOG_TEXT_LIMIT),
				"warnings": truncate("\n".join(warnings), LOG_TEXT_LIMIT),
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: the Import Log row is an audit trail that must survive the caller's rollback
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
	if len(candidate) > MAX_NAME_LENGTH or not NAME_PATTERN.fullmatch(candidate):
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


def _rewritten_warning(fields: list[str]) -> list[str]:
	"""Frappe rewrites ``<``/``>`` in the short text fields; say so rather than hide it."""
	if not fields:
		return []
	return [_("Markup was removed from these fields when saving: {0}.").format(", ".join(fields))]


def _origin_guard(server_name: str, uri: str):
	"""H0's ``origin_guard``: an existing record may be touched only by its own origin."""
	return lambda existing: _same_origin(existing, server_name, uri)


# --------------------------------------------------------------------------- whitelisted API


@frappe.whitelist(methods=["POST"])
def discover_mcp_skills(server_name: str) -> dict[str, Any]:
	"""List the skills an MCP server publishes, and which of them are already imported."""
	server = _require_access(server_name)
	try:
		entries = resources.discover_skills(server)
	except Exception as exc:
		raise discovery_failure(exc) from exc

	rows = []
	already: dict[str, str] = {}
	for entry in entries:
		imported = _find_imported(server.name, entry.uri)
		if imported:
			already[entry.uri] = imported
		files = entry.files or []
		importable = [
			f for f in files if f.uri != entry.uri and is_text_candidate(f.rel_path or "", f.mime_type)
		]
		rows.append(
			{
				"uri": entry.uri,
				"skill_path": entry.skill_path,
				"name": entry.name,
				"description": truncate(entry.description, 1024),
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

		snapshot = fetch_snapshot(server, uri)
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
				"local_baseline": snapshot.baseline(),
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
			rewritten = reconcile_stored(doc, snapshot.fields())
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			raise
		frappe.db.commit()  # nosemgrep: import/refresh is one atomic unit: commit once the savepoint block succeeded
		warnings.extend(_rewritten_warning(rewritten))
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
	snapshot = fetch_snapshot(server, doc.source_url)
	state = baseline_state(doc)
	edited = state != BASELINE_MATCH
	base: dict[str, Any] = {"skill": doc.name, "local_edits": edited, "warnings": snapshot.warnings}
	if state == BASELINE_UNKNOWN:
		base["baseline_unknown"] = True
		base["notice"] = _(
			"This skill has no recorded import baseline, so local edits cannot be ruled out. "
			"Applying a refresh needs force and replaces what is stored."
		)

	if snapshot.source_digest == doc.source_digest:
		return {**base, "changed": False, "applied": False}

	result: dict[str, Any] = {**base, "changed": True, "applied": False, "diff": diff(doc, snapshot)}
	if not apply:
		return result
	if edited and not force:
		if state == BASELINE_UNKNOWN:
			message = _(
				"Skill {0} has no recorded import baseline, so local edits cannot be ruled out. "
				"Use force to replace its content anyway."
			)
		else:
			message = _(
				"Skill {0} was edited locally; refresh would overwrite those edits. Use force to apply anyway."
			)
		frappe.throw(message.format(doc.name), SkillImportError)

	reset_to_draft = doc.status in ("Active", "Error")
	for key, value in snapshot.fields().items():
		doc.set(key, value)
	doc.source_digest = snapshot.source_digest
	doc.local_baseline = snapshot.baseline()
	doc.discovery_mode = snapshot.discovery_mode
	doc.last_refreshed = now_datetime()
	doc.set("skill_files", snapshot.file_rows())
	if reset_to_draft:
		doc.status = "Draft"
	savepoint = "mcp_skill_refresh"
	frappe.db.savepoint(savepoint)
	try:
		doc.save(ignore_permissions=True)
		rewritten = reconcile_stored(doc, snapshot.fields())
		doc.add_comment(
			"Info",
			_("Refreshed from MCP server {0} by {1}{2}.").format(
				doc.source_mcp_server,
				frappe.session.user,
				_(" (forced over local edits)") if edited else "",
			),
		)
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		raise
	frappe.db.commit()  # nosemgrep: import/refresh is one atomic unit: commit once the savepoint block succeeded
	warnings = [*snapshot.warnings, *_rewritten_warning(rewritten)]
	_write_log(doc.name, server.name, doc.source_url, "Success", None, ["Refreshed.", *warnings])
	result.update(
		{"applied": True, "status": doc.status, "reset_to_draft": reset_to_draft, "warnings": warnings}
	)
	return result
