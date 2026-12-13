"""run_report tool, report-type checks and Report Builder query building (split from policy.py)."""

import re


REPORT_TOOL = "run_report"
REPORT_METHOD = "frappe.desk.query_report.run"
REPORT_ROW_DEFAULT = 100
REPORT_ROW_MAX = 500


def run_report_tool_def():
	"""Tool definition (name, description, JSON schema) of the managed run_report tool."""
	return {
		"name": REPORT_TOOL,
		"description": (
			"Run a report on the remote site as the connected user (Script, Query and simple Report Builder reports) "
			f"and return its columns and rows, capped at {REPORT_ROW_DEFAULT} rows by default. Report Builder reports run as list queries under the user's permissions. Query and Script reports run raw SQL or Python on the remote site, ignore User Permissions, and run only when the binding enables code reports. "
			"Prepared Reports are not supported; Report Builder reports with group by or aggregates are not. Pass the report's filters, for example company and dates."
		),
		"parameters": {
			"type": "object",
			"properties": {
				"report_name": {"type": "string", "description": "Exact report name, for example Accounts Receivable."},
				"filters": {"type": "object", "description": "Report filters as an object (optional)."},
				"row_limit": {
					"type": "integer",
					"minimum": 1,
					"maximum": REPORT_ROW_MAX,
					"default": REPORT_ROW_DEFAULT,
					"description": "Maximum rows to return.",
				},
			},
			"required": ["report_name"],
		},
	}


def parse_report_arguments(arguments):
	"""Return ``(report_name, filters, row_limit, error)`` from the model's arguments."""
	import json

	args = arguments if isinstance(arguments, dict) else {}
	name = str(args.get("report_name") or "").strip()
	if not name:
		return None, None, None, "report_name is required."
	filters = args.get("filters")
	if isinstance(filters, str):
		try:
			filters = json.loads(filters) if filters.strip() else {}
		except ValueError:
			return None, None, None, "filters must be an object."
	if filters is None:
		filters = {}
	if not isinstance(filters, dict):
		return None, None, None, "filters must be an object."
	try:
		limit = int(args.get("row_limit") or REPORT_ROW_DEFAULT)
	except (TypeError, ValueError):
		return None, None, None, "row_limit must be a number."
	return name, filters, max(1, min(limit, REPORT_ROW_MAX)), None


CODE_REPORT_TYPES_SAFE = ("Report Builder",)


def check_report_type(report_type, ref_doctype, allow_code_reports):
	"""Fail closed on unknown metadata; Query and Script reports need the binding's allow_code_reports."""
	if not report_type or not ref_doctype:
		return "The report's type or doctype could not be determined, so it was not run."
	if report_type in CODE_REPORT_TYPES_SAFE:
		return None
	if not allow_code_reports:
		return (
			f"{report_type}s can run code or raw queries on the remote site and may show rows the connected user's "
			"permissions would normally hide. This binding does not allow them (allow code reports is off)."
		)
	return None


def check_report_scope(ref_doctype, allowed_doctypes):
	"""Refuse a report whose ref_doctype is outside a non-empty allowlist; fail closed when it is unknown."""
	if not (allowed_doctypes or "").strip():
		return None
	if not ref_doctype:
		return "This report's doctype could not be determined, so it cannot be checked against this binding's allowed doctypes."
	from huf.ai.remote_site.policy import doctype_allowed

	if not doctype_allowed(ref_doctype, allowed_doctypes):
		return f"Report on {ref_doctype} is outside this binding's allowed doctypes."
	return None


def shape_report_result(report_name, ref_doctype, payload, row_limit, report_type=None):
	"""Compact a frappe.desk.query_report.run payload: columns, capped rows and an explicit truncation note."""
	payload = payload if isinstance(payload, dict) else {}
	if isinstance(payload.get("result"), dict):
		payload = payload["result"]
	rows = payload.get("result")
	if not isinstance(rows, list):
		rows = []
	if payload.get("prepared_report") or payload.get("status") in ("Queued", "Started"):
		return {
			"success": False,
			"error_code": "prepared_report_unsupported",
			"error": "This is a Prepared Report (generated in the background on the remote site). run_report does not support it.",
		}
	columns = []
	for col in payload.get("columns") or []:
		if isinstance(col, dict):
			columns.append({k: col.get(k) for k in ("label", "fieldname", "fieldtype") if col.get(k) is not None})
		else:
			columns.append(str(col))
	total = len(rows)
	out = {
		"success": True,
		"report": report_name,
		"ref_doctype": ref_doctype,
		"columns": columns,
		"rows": rows[:row_limit],
		"total_rows": total,
		"returned_rows": min(total, row_limit),
		"truncated": total > row_limit,
	}
	if total > row_limit:
		out["truncation_note"] = (
			f"Showing {row_limit} of {total} rows. Narrow the filters to see the rest; the last row may be a total row that was cut."
		)
	if report_type:
		out["report_type"] = report_type
	if report_type == "Query Report":
		out["warning"] = (
			"Query Reports run raw SQL on the remote site: rows outside the connected user's User Permissions "
			"may be included."
		)
	for key in ("message", "report_summary"):
		if payload.get(key):
			out[key] = payload[key]
	return out


REPORT_BUILDER = "Report Builder"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ORDER = re.compile(r"^\s*(?:`tab[^`]+`\.)?`?([A-Za-z_][A-Za-z0-9_]*)`?\s*(asc|desc)?\s*$", re.I)
_OPS = {"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "is", "between", "is not"}


def _unsupported(reason):
	return None, {
		"success": False,
		"error_code": "unsupported_report_definition",
		"error": f"This Report Builder report uses something run_report cannot run safely ({reason}). Use list_documents instead.",
	}


def build_report_builder_query(report_json, ref_doctype, model_filters, row_limit):
	"""Turn a saved Report Builder ``json`` into list_documents arguments: ``(args, error)``.

	Only plain column lists on the report's own doctype with simple filters and one sort are supported.
	Group by, aggregates, child-table columns and unknown shapes give an ``unsupported_report_definition`` error.
	"""
	import json

	if not ref_doctype:
		return _unsupported("the report doctype is unknown")
	data = report_json
	if isinstance(data, str):
		try:
			data = json.loads(data) if data.strip() else {}
		except ValueError:
			return _unsupported("the saved definition is not valid JSON")
	if not isinstance(data, dict):
		return _unsupported("the saved definition has an unknown format")
	if data.get("group_by"):
		return _unsupported("group by")
	if data.get("add_totals_row"):
		return _unsupported("totals row")
	fields = []
	for col in data.get("fields") or data.get("columns") or []:
		if isinstance(col, dict):
			if col.get("aggregate") or col.get("aggregate_function"):
				return _unsupported("aggregate column")
			name, dt = col.get("fieldname"), col.get("doctype") or ref_doctype
		elif isinstance(col, (list, tuple)) and len(col) == 2:
			name, dt = col
		else:
			return _unsupported("unknown column format")
		if dt != ref_doctype:
			return _unsupported("columns from a child table")
		if not isinstance(name, str) or not _IDENT.match(name):
			return _unsupported(f"column {name!r}")
		if name not in fields:
			fields.append(name)
	if not fields:
		fields = ["name"]
	filters = []
	for f in data.get("filters") or []:
		if not isinstance(f, (list, tuple)) or len(f) < 4:
			return _unsupported("unknown filter format")
		dt, field, op, value = f[0], f[1], str(f[2]).lower(), f[3]
		if dt != ref_doctype:
			return _unsupported("filters on a child table")
		if not (isinstance(field, str) and _IDENT.match(field)) or op not in _OPS:
			return _unsupported(f"filter {field!r} {op!r}")
		filters.append([field, op, value])
	for field, value in (model_filters or {}).items():
		if not _IDENT.match(str(field)) or isinstance(value, (dict, list, tuple)) and not (
			isinstance(value, (list, tuple)) and len(value) == 2 and str(value[0]).lower() in _OPS
		):
			return None, {"success": False, "error": f"Unsupported filter {field!r} for a Report Builder report."}
		if isinstance(value, (list, tuple)):
			filters.append([field, str(value[0]).lower(), value[1]])
		else:
			filters.append([field, "=", value])
	order_by = None
	sort_by = data.get("sort_by")
	if sort_by:
		if not (isinstance(sort_by, str) and _IDENT.match(sort_by)):
			return _unsupported("sort")
		direction = str(data.get("sort_order") or "desc").lower()
		order_by = f"{sort_by} {'asc' if direction == 'asc' else 'desc'}"
	elif data.get("order_by"):
		m = _ORDER.match(str(data["order_by"]))
		if not m:
			return _unsupported("sort")
		order_by = f"{m.group(1)} {(m.group(2) or 'asc').lower()}"
	args = {"doctype": ref_doctype, "fields": fields, "limit": row_limit + 1}
	if filters:
		args["filters"] = filters
	if order_by:
		args["order_by"] = order_by
	return args, None


def shape_report_builder_result(report_name, ref_doctype, args, rows, row_limit):
	"""Shape list_documents rows (fetched with limit+1) as a run_report result."""
	rows = rows if isinstance(rows, list) else []
	truncated = len(rows) > row_limit
	out = {
		"success": True,
		"report": report_name,
		"ref_doctype": ref_doctype,
		"report_type": REPORT_BUILDER,
		"columns": [{"fieldname": f} for f in args["fields"]],
		"rows": rows[:row_limit],
		"returned_rows": min(len(rows), row_limit),
		"truncated": truncated,
		"note": "Run as a list query with the connected user's permissions and User Permissions.",
	}
	if truncated:
		out["truncation_note"] = f"Showing the first {row_limit} rows; more exist. Narrow the filters to see the rest."
	return out

