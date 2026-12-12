"""Storage and permission checked reads for declarative DeskAI reports."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

import frappe

from huf.ai.deskai.app_builder.validation import TIMESPANS
from huf.ai.deskai.contracts import ContractError

REPORT_DOCTYPE = "Huf Relative Report"
DEFAULT_PAGE_LENGTH = 50
MAX_PAGE_LENGTH = 100


def persist_relative_report(row: dict[str, Any], role: str, module: str | None = None):
	# Huf Relative Report rows are module-less; the shared page is reached from the workspace.
	"""Build an unsaved app-owned report definition after blueprint validation."""
	return frappe.get_doc(
		{
			"doctype": REPORT_DOCTYPE,
			"report_name": row["name"],
			"source_doctype": row["doctype"],
			"role": role,
			"columns": frappe.as_json(list(row["columns"])),
			"filters": frappe.as_json([list(condition) for condition in row["filters"]]),
			"disabled": 0,
		}
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_relative_report(report_id: str, start: int = 0, page_length: int = DEFAULT_PAGE_LENGTH) -> dict:
	"""Read one saved declarative report under the session user's permissions."""
	start = _bounded_int(start, "start", 0, 1_000_000)
	page_length = _bounded_int(page_length, "page_length", 1, MAX_PAGE_LENGTH)
	if not isinstance(report_id, str) or not report_id.strip():
		raise ContractError("report_id must be a non-empty string")
	try:
		report = frappe.get_doc(REPORT_DOCTYPE, report_id)
	except frappe.DoesNotExistError:
		raise ContractError("Saved report is unavailable") from None
	if report.disabled:
		raise ContractError("Saved report is unavailable")
	if report.role not in set(frappe.get_roles()):
		frappe.throw("You do not have permission to run this report", frappe.PermissionError)
	source = report.source_doctype
	if not frappe.has_permission(source, "read") or not frappe.has_permission(source, "report"):
		frappe.throw("You do not have permission to read this report source", frappe.PermissionError)
	columns, conditions = _definition(report)
	meta = frappe.get_meta(source)
	used_fields = set(columns) | {condition[0] for condition in conditions}
	if not used_fields <= _permitted_fields(meta):
		frappe.throw("This report contains fields you cannot read", frappe.PermissionError)
	today = _today()
	filters = []
	for condition in conditions:
		filters.extend(_runtime_filters(condition, meta, today))
	rows = frappe.get_list(
		source,
		fields=columns,
		filters=filters,
		order_by="modified desc, name asc",
		limit_start=start,
		limit_page_length=page_length + 1,
	)
	return {
		"report_id": report.name,
		"columns": columns,
		"rows": rows[:page_length],
		"start": start,
		"page_length": page_length,
		"has_more": len(rows) > page_length,
	}


def _definition(report: Any) -> tuple[list[str], list[list]]:
	try:
		columns = frappe.parse_json(report.columns)
		conditions = frappe.parse_json(report.filters)
	except (TypeError, ValueError):
		raise ContractError("Saved report is unavailable") from None
	if not isinstance(columns, list) or not columns or not all(isinstance(item, str) for item in columns):
		raise ContractError("Saved report is unavailable")
	if not isinstance(conditions, list) or any(
		not isinstance(item, list) or len(item) != 3 for item in conditions
	):
		raise ContractError("Saved report is unavailable")
	return columns, conditions


def _permitted_fields(meta: Any) -> set[str]:
	permitted = set(meta.get_permitted_fieldnames(user=frappe.session.user, permission_type="read"))
	allowed = set()
	for fieldname in permitted:
		field = meta.get_field(fieldname)
		if field is None or (not getattr(field, "hidden", 0) and not getattr(field, "mask", 0)):
			allowed.add(fieldname)
	return allowed | {"name"}


def _runtime_filters(condition: list, meta: Any, today: Any) -> list:
	fieldname, operator, value = condition
	field = meta.get_field(fieldname)
	if field is None and fieldname not in {"name", "creation", "modified", "owner"}:
		raise ContractError("Saved report is unavailable")
	fieldtype = field.fieldtype if field else None
	if operator == "before_today":
		if fieldtype != "Date" or value is not None:
			raise ContractError("before_today is only supported for Date fields")
		return [[fieldname, "is", "set"], [fieldname, "<", today.isoformat()]]
	if operator == "timespan":
		if fieldtype not in {"Date", "Datetime"} or not isinstance(value, str) or value not in TIMESPANS:
			raise ContractError("Saved report is unavailable")
		return [[fieldname, "timespan", value]]
	if operator not in {"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in"}:
		raise ContractError("Saved report is unavailable")
	return [[fieldname, operator, value]]


def _today():
	from frappe.utils import getdate

	return getdate()


def _bounded_int(value: Any, name: str, minimum: int, maximum: int) -> int:
	if isinstance(value, str) and value.isdecimal():
		value = int(value)
	if type(value) is not int or not minimum <= value <= maximum:
		raise ContractError(f"{name} is outside the allowed range")
	return value
