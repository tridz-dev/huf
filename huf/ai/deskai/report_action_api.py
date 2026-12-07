"""Approved create or update of one Report Builder report.

This follows ``frappe.desk.reportview.save_report`` semantics for Report Builder
reports only. Query and Script reports, and the Query Report endpoint, are out of
scope: any request that names them is rejected before a proposal exists.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.contracts import (
	VERSION,
	ContractError,
	user_message,
	validate_action,
	validate_context,
)
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

ACTION_KIND = "report_builder_save"
TARGET_DOCTYPE = "Report"
NEW_REVISION = "new"
PREVIEW_ROWS = 5
MAX_FIELDS = 30
MAX_FILTERS = 10
MAX_PAGE_LENGTH = 500
ARG_FIELDS = frozenset({"report_name", "ref_doctype", "fields", "filters", "order_by", "page_length"})
OPERATORS = frozenset({"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in"})
FIELDNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,139}$")
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_report_save" for prefix in ("/api", "/api/v1", "/api/v2")
)


@frappe.whitelist(methods=["POST"])
def propose_report_save(payload: Any = None) -> dict[str, Any]:
	"""Review one Report Builder change and issue an approval without saving."""
	try:
		_, action = _request(payload, confirming=False)
		generation = _require_policy()
		_, review = _review(action, for_update=False)
		preview = _preview(review)
		approval_id = action_claims.issue_approval(_bind_review(action, review), policy_generation=generation)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	public = {key: value for key, value in review.items() if key != "settings"}
	return {"version": VERSION, "approval_id": approval_id, "preview": preview, **public}


@frappe.whitelist(methods=["POST"])
def confirm_report_save(payload: Any = None) -> dict[str, Any]:
	"""Claim a reviewed proposal and save exactly the approved settings."""
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw("Report save confirmation requires its dedicated POST endpoint", frappe.PermissionError)
	try:
		data, action = _request(payload, confirming=True)
		generation = _require_policy()
		_, review = _review(action, for_update=True)
		action_claims.claim_approval(
			data["approval_id"], _bind_review(action, review), policy_generation=generation
		)
		with action_claims.recorded_outcome(data["approval_id"]):
			name = _save_report(review["report_name"], review["ref_doctype"], review["settings"])
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {
		"version": VERSION,
		"status": "saved",
		"report_name": name,
		"ref_doctype": review["ref_doctype"],
		"fields": review["fields"],
		"removed_fields": review["removed_fields"],
		"settings_sha256": review["settings_sha256"],
	}


def _save_report(name: str, doctype: str, settings: str) -> str:
	from frappe.desk.reportview import save_report

	return save_report(name, doctype, settings)


def _request(payload: Any, *, confirming: bool) -> tuple[Mapping, dict[str, Any]]:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("Report request must be valid JSON") from exc
	fields = {"version", "context", "action"}
	if confirming:
		fields.add("approval_id")
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("Report request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")
	context = validate_context(payload["context"])
	action = validate_action(payload["action"])
	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if action["kind"] != ACTION_KIND or action["target"]["doctype"] != TARGET_DOCTYPE:
		raise ContractError("unsupported Report action or target")
	if context["context_id"] != action["context_id"]:
		raise ContractError("Report action does not match the reviewed context")
	args = action["args"]
	if set(args) - ARG_FIELDS or {"report_name", "ref_doctype", "fields"} - set(args):
		raise ContractError("Report Builder arguments are missing or unrecognized")
	if args["report_name"] != action["target"]["docname"]:
		raise ContractError("Report target does not match report_name")
	if context["doctype"] == TARGET_DOCTYPE and (
		context["docname"] != action["target"]["docname"]
		or context["modified"] != action["expected_revision"]
	):
		raise ContractError("Report action does not match the reviewed context")
	return payload, action


def _require_policy() -> int:
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed, list) or ACTION_KIND not in allowed:
		frappe.throw("DeskAI Report Builder saving is disabled", frappe.PermissionError)
	return int(settings.policy_generation or 0)


def _existing_report(name: str, *, for_update: bool) -> Any | None:
	if not frappe.db.exists("Report", name):
		return None
	return frappe.get_doc("Report", name, for_update=for_update)


def _has_permission(doctype: str, ptype: str, doc: Any = None) -> bool:
	return bool(frappe.has_permission(doctype, ptype, doc=doc))


def _permitted_fields(doctype: str) -> list[str]:
	from frappe.model import get_permitted_fields

	return list(get_permitted_fields(doctype))


def _review(action: dict[str, Any], *, for_update: bool) -> tuple[Any, dict[str, Any]]:
	args = action["args"]
	name, ref_doctype = args["report_name"], args["ref_doctype"]
	if not isinstance(name, str) or not name.strip() or not isinstance(ref_doctype, str):
		raise ContractError("report_name and ref_doctype must be strings")
	report = _existing_report(name, for_update=for_update)
	if report is None:
		revision = NEW_REVISION
		if not _has_permission("Report", "create"):
			frappe.throw("You don't have permission to create Report records.", frappe.PermissionError)
	else:
		# Only the Report Builder flavour is editable here; Query and Script reports are never touched.
		if report.report_type != "Report Builder":
			raise ContractError("Only reports of type Report Builder can be edited")
		if report.is_standard == "Yes":
			raise ContractError("Standard Reports cannot be edited")
		if report.ref_doctype != ref_doctype:
			raise ContractError("ref_doctype does not match the existing report")
		if not _has_permission("Report", "read", report):
			frappe.throw("Insufficient Permissions for reading Report", frappe.PermissionError)
		if report.owner != frappe.session.user and not _has_permission("Report", "write", report):
			frappe.throw("Insufficient Permissions for editing Report", frappe.PermissionError)
		revision = str(report.modified)
	if action["expected_revision"] != revision:
		frappe.throw("The report changed. Review the current report.", frappe.TimestampMismatchError)
	if not frappe.db.exists("DocType", ref_doctype) or not _has_permission(ref_doctype, "read"):
		frappe.throw(f"You don't have permission to read {ref_doctype}", frappe.PermissionError)
	if frappe.get_meta(ref_doctype).issingle:
		raise ContractError("Single DocTypes cannot be the source of a report")

	permitted = set(_permitted_fields(ref_doctype))
	requested = _fieldnames(args["fields"])
	kept = [field for field in requested if field in permitted]
	removed = [field for field in requested if field not in permitted]
	if not kept:
		raise ContractError("No requested field is visible to you")
	filters = _filters(args.get("filters", []), permitted)
	order = _order_by(args.get("order_by"), permitted)
	page_length = _page_length(args.get("page_length", 20))
	settings = {
		"fields": [[field, ref_doctype] for field in kept],
		"filters": [[ref_doctype, field, op, value] for field, op, value in filters],
		"order_by": f"`tab{ref_doctype}`.`{order[0]}` {order[1]}" if order else None,
		"add_totals_row": 0,
		"page_length": page_length,
		"column_widths": {},
	}
	if order is None:
		del settings["order_by"]
	encoded = json.dumps(settings, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
	return report, {
		"report_name": name,
		"ref_doctype": ref_doctype,
		"exists": report is not None,
		"reviewed_revision": revision,
		"fields": kept,
		"removed_fields": removed,
		"filters": [list(item) for item in filters],
		"order_by": list(order) if order else None,
		"page_length": page_length,
		"settings": encoded,
		"settings_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
	}


def _fieldnames(value: Any) -> list[str]:
	if not isinstance(value, list) or not 1 <= len(value) <= MAX_FIELDS:
		raise ContractError(f"fields must be a list of 1 to {MAX_FIELDS} field names")
	names: list[str] = []
	for item in value:
		if not isinstance(item, str) or not FIELDNAME.match(item):
			raise ContractError("fields must be plain field names of the source DocType")
		if item not in names:
			names.append(item)
	return names


def _filters(value: Any, permitted: set[str]) -> list[tuple[str, str, Any]]:
	if not isinstance(value, list) or len(value) > MAX_FILTERS:
		raise ContractError(f"filters must be a list of at most {MAX_FILTERS} items")
	parsed = []
	for item in value:
		if not isinstance(item, list) or len(item) != 3:
			raise ContractError("each filter must be [field, operator, value]")
		field, op, operand = item
		if not isinstance(field, str) or not FIELDNAME.match(field) or op not in OPERATORS:
			raise ContractError("unsupported filter field or operator")
		if field not in permitted:
			# Filtering on a hidden field would leak its values through row counts.
			raise ContractError("filters may only use fields visible to you")
		if isinstance(operand, list):
			ok = op in {"in", "not in"} and all(_scalar(v) for v in operand)
		else:
			ok = _scalar(operand) and op not in {"in", "not in"}
		if not ok:
			raise ContractError("unsupported filter value")
		parsed.append((field, op, operand))
	return parsed


def _scalar(value: Any) -> bool:
	return value is None or isinstance(value, str | int | float | bool)


def _order_by(value: Any, permitted: set[str]) -> tuple[str, str] | None:
	if value is None:
		return None
	if not isinstance(value, Mapping) or set(value) != {"field", "direction"}:
		raise ContractError("order_by must be {field, direction}")
	field, direction = value["field"], value["direction"]
	if not isinstance(field, str) or field not in permitted or direction not in {"asc", "desc"}:
		raise ContractError("order_by must use a visible field and asc or desc")
	return field, direction


def _page_length(value: Any) -> int:
	if type(value) is not int or not 1 <= value <= MAX_PAGE_LENGTH:
		raise ContractError(f"page_length must be an integer from 1 to {MAX_PAGE_LENGTH}")
	return value


def _preview(review: dict[str, Any]) -> dict[str, Any]:
	"""Run the saved settings as the current user; get_list enforces row and field permissions."""
	order = review["order_by"]
	rows = frappe.get_list(
		review["ref_doctype"],
		fields=review["fields"],
		filters=[[field, op, value] for field, op, value in review["filters"]],
		order_by=f"{order[0]} {order[1]}" if order else None,
		limit_page_length=min(PREVIEW_ROWS, review["page_length"]),
	)
	return {"columns": review["fields"], "rows": [[row.get(f) for f in review["fields"]] for row in rows]}


def _bind_review(action: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
	# Approval binds the server-computed settings, not just the user's requested arguments.
	bound = {key: value for key, value in review.items() if key != "settings"}
	return {**action, "args": bound}


if ACTION_KIND not in action_registry.kinds():
	action_registry.register(ACTION_KIND, f"{__name__}.confirm_report_save", ACTION_KIND, True)
