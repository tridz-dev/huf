# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Skills read from an app's ``skills/`` folder are owned by the files, not by the form."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import escape_html

SOURCE_PREFIX = "skills/"

# Everything the folder scan writes from SKILL.md and the files beside it. Changing any of these
# on the record would make the database disagree with the file the app ships.
LOCKED_FIELDS = (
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
	"instructions",
	"source_type",
	"source_path",
	"provider_app",
)


def is_file_backed(doc) -> bool:
	"""True for a record the folder scan owns: App Provided with a ``skills/...`` source path."""
	return doc.get("source_type") == "App Provided" and (doc.get("source_path") or "").startswith(
		SOURCE_PREFIX
	)


def sync_scan_mark(doc) -> None:
	"""Keep ``disabled_by_folder_scan`` true to what the scan did.

	Only the scan sets it (with ``db.set_value`` when a folder vanishes). A save from anyone else
	cannot set it, and changing the status by hand clears it, so the scan never overrides an
	administrator's own decision to disable or enable a skill.
	"""
	if doc.flags.get("app_folder_scan"):
		return
	before = doc.get_doc_before_save()
	if before is None or doc.get("status") != before.get("status"):
		doc.disabled_by_folder_scan = 0
	else:
		doc.disabled_by_folder_scan = before.get("disabled_by_folder_scan") or 0


def _file_rows(doc) -> list[tuple[str, str]]:
	return sorted((row.file_path or "", row.content or "") for row in doc.get("skill_files") or [])


def enforce_read_only(doc) -> None:
	"""Refuse edits to a file-backed skill's content, and forged file-backed records.

	The scan sets ``doc.flags.app_folder_scan``; flags cannot be set through the REST API.
	"""
	if doc.flags.get("app_folder_scan"):
		return
	before = doc.get_doc_before_save()
	if before is None:
		if is_file_backed(doc):
			frappe.throw(
				_("Skills from an app folder are created by the app skill sync, not by hand."),
				frappe.PermissionError,
			)
		return
	if not is_file_backed(before):
		if is_file_backed(doc):
			frappe.throw(
				_("A skill cannot be turned into an app folder skill by hand."), frappe.PermissionError
			)
		return
	changed = [field for field in LOCKED_FIELDS if (doc.get(field) or "") != (before.get(field) or "")]
	if _file_rows(doc) != _file_rows(before):
		changed.append("skill_files")
	if changed:
		frappe.throw(
			_(
				"This skill comes from the {0} app's skills folder, so {1} cannot be edited here. "
				"Edit the file in the app instead."
			).format(frappe.bold(escape_html(before.provider_app or "?")), ", ".join(changed))
		)


def remember_deletion(doc) -> None:
	"""Called when a Skill is deleted: an administrator's delete of a folder skill is respected.

	The scan then leaves that folder alone (it would otherwise insert the record again, Active, on the
	next migrate). The mark is dropped when the app's folder disappears, or by ``scan.clear_deleted``.
	The scan's own writes never delete, so any delete of a file-backed record is a decision.
	"""
	if not is_file_backed(doc) or not doc.get("provider_app"):
		return
	from huf.ai.skills.app_folders import scan

	directory = (doc.get("source_path") or "")[len(SOURCE_PREFIX) :].split("/", 1)[0]
	if directory:
		scan.remember_deleted(doc.provider_app, directory)
