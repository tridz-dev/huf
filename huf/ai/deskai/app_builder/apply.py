"""Create validated custom DocTypes, Report Builder records and a workspace."""

# ruff: noqa: BLE001, TRY003

from __future__ import annotations

import json
import re
import uuid
from typing import Any
from urllib.parse import urlencode

import frappe

from huf.ai.deskai.app_builder.relative_reports import persist_relative_report
from huf.ai.deskai.app_builder.validation import validate_blueprint
from huf.ai.deskai.contracts import ContractError


def apply_blueprint(spec: dict) -> dict[str, Any]:
	"""Persist a new app bundle; report irreversible partial DDL explicitly."""
	blueprint = validate_blueprint(spec)
	_require_builder()
	relative_reports = [report for report in blueprint["reports"] if _is_relative_report(report)]
	if relative_reports:
		if not frappe.db.table_exists("Huf Relative Report") or not frappe.db.exists(
			"Page", "huf_relative_report"
		):
			raise ContractError("Relative-date reports require the installed Huf report viewer")
		for report in relative_reports:
			if frappe.db.exists("Huf Relative Report", report["name"]):
				raise ContractError(f"Relative report {report['name']!r} already exists")
	created: dict[str, list[str]] = {"doctypes": [], "reports": [], "workspaces": []}
	current = "preflight"
	try:
		for row in blueprint["doctypes"]:
			current = f"DocType {row['name']}"
			_doc_type(row, blueprint["role"]).insert()
			frappe.clear_cache(doctype=row["name"])
			created["doctypes"].append(row["name"])
		for row in blueprint["reports"]:
			current = f"Report {row['name']}"
			builder = persist_relative_report if _is_relative_report(row) else _report
			builder(row, blueprint["role"]).insert()
			created["reports"].append(row["name"])
		current = f"Workspace {blueprint['title']}"
		workspace = _workspace(blueprint)
		workspace.insert()
		created["workspaces"].append(blueprint["title"])
		from frappe.desk.doctype.workspace.workspace import add_to_sidebar

		add_to_sidebar(workspace)
		return {
			"status": "created",
			"title": blueprint["title"],
			"label": blueprint["title"],
			"role": blueprint["role"],
			"route": f"/app/{blueprint['title'].lower().replace(' ', '-')}",
			**created,
		}
	except Exception as exc:
		prior = ", ".join(created["doctypes"] + created["reports"] + created["workspaces"]) or "none"
		raise ContractError(
			f"Blueprint partially applied; created: {prior}; failed at {current} ({type(exc).__name__}). "
			"DocType schema changes may persist; do not retry without reviewing the site."
		) from None


def _require_builder() -> None:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if user != "Administrator" or not frappe.has_permission("DocType", "create"):
		frappe.throw("Administrator permission is required to create DocTypes", frappe.PermissionError)
	for doctype in ("Report", "Workspace"):
		frappe.has_permission(doctype, "create", throw=True)


def _doc_type(row: dict[str, Any], role: str):
	fields = []
	for item in row["fields"]:
		field = {
			"fieldname": item["fieldname"],
			"label": item["label"],
			"fieldtype": item["fieldtype"],
			"reqd": int(item["required"]),
			"in_list_view": int(item["in_list_view"]),
		}
		if "options" in item:
			field["options"] = item["options"]
		if "default" in item:
			default = item["default"]
			field["default"] = str(int(default)) if item["fieldtype"] == "Check" else default
		fields.append(field)
	first_data = next((field["fieldname"] for field in fields if field["fieldtype"] == "Data"), None)
	prefix = re.sub(r"[^A-Z0-9]", "", row["name"].upper())[:8] or "REC"
	return frappe.get_doc(
		{
			"doctype": "DocType",
			"name": row["name"],
			"custom": 1,
			"module": "Huf",
			"engine": "InnoDB",
			"autoname": f"format:{prefix}-{{####}}",
			"title_field": first_data,
			"sort_field": "modified",
			"sort_order": "DESC",
			"track_changes": 1,
			"fields": fields,
			"permissions": [{"role": role, "read": 1, "write": 1, "create": 1, "delete": 0, "report": 1}],
		}
	)


def _is_relative_report(row: dict) -> bool:
	return any(operator == "before_today" for _, operator, _ in row["filters"])


def _report(row: dict[str, Any], role: str):
	settings = {
		"fields": [[field, row["doctype"]] for field in row["columns"]],
		# The native filter widget matches "Timespan" case-sensitively.
		"filters": [
			[row["doctype"], field, "Timespan" if operator == "timespan" else operator, value]
			for field, operator, value in row["filters"]
		],
		"add_totals_row": 0,
		"page_length": 100,
		"column_widths": {},
	}
	return frappe.get_doc(
		{
			"doctype": "Report",
			"report_name": row["name"],
			"ref_doctype": row["doctype"],
			"report_type": "Report Builder",
			"is_standard": "No",
			"json": json.dumps(settings, ensure_ascii=False, separators=(",", ":")),
			"roles": [{"role": role}],
		}
	)


def _workspace(blueprint: dict[str, Any]):
	links, shortcuts, content = [], [], []
	for doctype in blueprint["doctypes"]:
		_add_link(links, shortcuts, content, doctype["name"], doctype["name"], "DocType")
	for report in blueprint["reports"]:
		if _is_relative_report(report):
			query = urlencode({"report_id": report["name"]})
			shortcuts.append(
				{"label": report["name"], "type": "URL", "url": f"/desk/huf_relative_report?{query}"}
			)
			_add_shortcut_block(content, report["name"])
		else:
			_add_link(links, shortcuts, content, report["name"], report["name"], "Report")
	return frappe.get_doc(
		{
			"doctype": "Workspace",
			"label": blueprint["title"],
			"title": blueprint["title"],
			"module": "Huf",
			"type": "Workspace",
			"icon": "folder",
			"public": 1,
			"standard": 0,
			"roles": [{"role": blueprint["role"]}],
			"hide_custom": 0,
			"content": json.dumps(content, ensure_ascii=False, separators=(",", ":")),
			"shortcuts": shortcuts,
			"links": links,
		}
	)


def _add_link(links: list, shortcuts: list, content: list, label: str, target: str, kind: str) -> None:
	links.append(
		{
			"label": label,
			"link_to": target,
			"link_type": kind,
			"type": "Link",
			"hidden": 0,
			"is_query_report": 0,
		}
	)
	shortcuts.append(
		{"label": label, "link_to": target, "type": kind, "doc_view": "List" if kind == "DocType" else ""}
	)
	_add_shortcut_block(content, label)


def _add_shortcut_block(content: list, label: str) -> None:
	content.append(
		{"id": uuid.uuid4().hex[:12], "type": "shortcut", "data": {"shortcut_name": label, "col": 4}}
	)
