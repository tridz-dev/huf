"""Validate a small declarative schema, workspace and Report Builder bundle."""

# ruff: noqa: TRY003

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import date, datetime
from graphlib import CycleError, TopologicalSorter
from typing import Any

import frappe
from frappe.model.document import RESERVED_KEYWORDS

from huf.ai.deskai.contracts import ContractError
from huf.ai.tools.doctype_guard import is_denylisted

MAX_DOCTYPES = 8
MAX_FIELDS = 40
MAX_REPORTS = 12
MAX_COLUMNS = 20
MAX_FILTERS = 10
MAX_HOME_ACTIONS = 6
MAX_HOME_LISTS = 2
MAX_HOME_COUNTS = 4
HOME_OPEN = frozenset({"new", "list"})
HOME_GROUPS = frozenset({"main", "setup"})
FIELD_TYPES = frozenset({"Data", "Small Text", "Int", "Float", "Date", "Datetime", "Check", "Select", "Link"})
FILTER_OPERATORS = frozenset(
	{"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "timespan", "before_today"}
)
TIMESPANS = frozenset(
	{
		"today",
		"yesterday",
		"tomorrow",
		"last 7 days",
		"last 14 days",
		"last 30 days",
		"last 90 days",
		"last 6 months",
		"this week",
		"last week",
		"next week",
		"this month",
		"last month",
		"next month",
		"this quarter",
		"last quarter",
		"this year",
		"last year",
		"next 7 days",
		"next 14 days",
		"next 30 days",
		"next quarter",
		"next 6 months",
		"next year",
	}
)
FIELDNAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
DOCTYPE_NAME = re.compile(r"^[A-Z][A-Za-z0-9 ]{0,59}$")
WORKSPACE_TITLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 -]{0,79}$")
FORBIDDEN_ROLES = frozenset({"Administrator", "System Manager", "Desk User", "All", "Guest", "Employee"})
SYSTEM_FIELDS = frozenset({"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"})
RESTRICTED_FIELDS = (
	SYSTEM_FIELDS
	| RESERVED_KEYWORDS
	| frozenset({"autoname", "parent", "parentfield", "parenttype", "file_list"})
)


def validate_blueprint(spec: dict) -> dict:
	"""Return a normalized blueprint after checking names, links and report filters."""
	from huf.ai.deskai.app_builder import schema

	spec = schema.normalize_blueprint(spec)
	schema.check_blueprint(spec)  # every structural problem at once; the checks below need the database
	required = {"title", "role", "doctypes", "reports"}
	if not isinstance(spec, Mapping) or not required <= set(spec) or set(spec) - required - {"home", "icon"}:
		raise ContractError(
			"blueprint must contain exactly title, role, doctypes and reports (and optionally home)"
		)
	title = _text(spec["title"], "title", 1, 80)
	if not WORKSPACE_TITLE.fullmatch(title):
		raise ContractError("title may contain only letters, numbers, spaces and hyphens")
	role = _role(spec["role"])
	doctype_rows = _doctypes(spec["doctypes"])
	by_name = {row["name"]: row for row in doctype_rows}
	if title.casefold() in {name.casefold() for name in by_name}:
		# the title names the module and workspace; Frappe refuses a DocType named like its module,
		# and the workspace route would collide with the DocType list route
		raise ContractError(
			f"title {title!r} must differ from every DocType name; name the app for the job (e.g. {title + ' Desk'!r})"
		)
	dependencies = {name: [] for name in by_name}
	for row in doctype_rows:
		for field in row["fields"]:
			if field["fieldtype"] != "Link":
				continue
			target = field["options"]
			if target in by_name:
				dependencies[row["name"]].append(target)
			elif is_denylisted(target) or not frappe.db.exists("DocType", target):
				raise ContractError(
					f"Link target {target!r} is not available; Link only to DocTypes in this blueprint or ordinary "
					"existing DocTypes (not User, Role or other system DocTypes); use a Data field for a person's name"
				)
			elif not frappe.has_permission(target, "read"):
				raise ContractError(f"You do not have read access to Link target {target!r}")
	try:
		doctype_rows = [by_name[name] for name in TopologicalSorter(dependencies).static_order()]
	except CycleError as exc:
		raise ContractError("New DocTypes cannot have circular Link dependencies") from exc
	reports = _reports(spec["reports"], by_name)
	doctype_labels = {name.casefold() for name in by_name}
	if any(report["name"].casefold() in doctype_labels for report in reports):
		raise ContractError("Workspace shortcuts need different names for DocTypes and reports")
	if frappe.db.exists("Workspace", title):
		raise ContractError(f"Workspace {title!r} already exists; app builder is create-only")
	# The app gets its own module named after the title; never take over a standard module.
	if frappe.db.exists("Module Def", title) and not frappe.db.get_value("Module Def", title, "custom"):
		raise ContractError(
			f"Module {title!r} already exists and belongs to an installed app; choose another title"
		)
	normalized = {"title": title, "role": role, "doctypes": doctype_rows, "reports": reports}
	if "icon" in spec:
		normalized["icon"] = spec["icon"]
	from huf.ai.deskai.app_builder import icons

	icons.dedupe_explicit(normalized)  # an icon repeated inside one app is replaced, never accepted silently
	if "home" in spec:
		normalized["home"] = _home(spec["home"], by_name)
	return normalized


def _home(value: Any, doctypes: dict[str, dict[str, Any]]) -> dict[str, Any]:
	"""Validate the optional typed home page; the compiler never receives free-form markup."""
	allowed = {"primary", "actions", "lists", "counts", "landing", "subtitle"}
	if not isinstance(value, Mapping) or set(value) - allowed:
		raise ContractError("home may only contain primary, actions, lists, counts, landing and subtitle")
	home: dict[str, Any] = {}
	if "subtitle" in value:
		subtitle = value["subtitle"]
		if subtitle is not None and not (isinstance(subtitle, str) and not subtitle.strip()):
			home["subtitle"] = _text(subtitle, "home subtitle", 1, 140)
	if "primary" in value:
		home["primary"] = _home_item(
			value["primary"], doctypes, "home primary", {"label", "doctype", "open", "filters"}, groups=False
		)
	for key, limit, extra in (
		("actions", MAX_HOME_ACTIONS, {"open", "group"}),
		("lists", MAX_HOME_LISTS, set()),
		("counts", MAX_HOME_COUNTS, set()),
	):
		if key not in value:
			continue
		items = value[key]
		if not isinstance(items, list) or len(items) > limit:
			raise ContractError(f"home {key} must be a list of at most {limit} items")
		rows = [
			_home_item(
				item, doctypes, f"home {key[:-1]}", {"label", "doctype", "filters"} | extra, key == "actions"
			)
			for item in items
		]
		labels = [row["label"].casefold() for row in rows]
		if len(set(labels)) != len(labels):
			raise ContractError(f"home {key} labels must be unique")
		home[key] = rows
	if "landing" in value:
		home["landing"] = _bool(value["landing"], "landing")
	return home


def _home_item(
	item: Any, doctypes: dict[str, dict[str, Any]], where: str, allowed: set[str], groups: bool
) -> dict[str, Any]:
	if not isinstance(item, Mapping) or set(item) - allowed or not {"label", "doctype"} <= set(item):
		raise ContractError(f"{where} has missing or unsupported properties")
	label = _text(item["label"], f"{where} label", 1, 60)
	if '"' in label:
		raise ContractError(f"{where} label must not contain double quotes")
	doctype = item["doctype"]
	if not isinstance(doctype, str) or doctype not in doctypes:
		raise ContractError(f"{where} doctype {doctype!r} must be one of the new DocTypes")
	row: dict[str, Any] = {"label": label, "doctype": doctype}
	if "open" in allowed:
		if item.get("open") not in HOME_OPEN:
			raise ContractError(f"{where} open must be 'new' or 'list'")
		row["open"] = item["open"]
	if groups:
		if item.get("group") not in HOME_GROUPS:
			raise ContractError(f"{where} group must be 'main' or 'setup'")
		row["group"] = item["group"]
	if "filters" in item:
		if row.get("open") == "new":
			raise ContractError(f"{where} filters are only allowed with open 'list'")
		allowed_fields = {f["fieldname"] for f in doctypes[doctype]["fields"]} | {
			"name",
			"creation",
			"modified",
			"owner",
		}
		filters = _filters(item["filters"], allowed_fields, doctypes[doctype])
		if any(operator == "before_today" for _, operator, _ in filters):
			# Frappe's native filters have no "before today" operator: Timespan values are ranges that
			# include today and db_query does not resolve "Today" as an operand. Overdue stays a report.
			raise ContractError(f"{where} filters cannot use before_today; put overdue in a report")
		row["filters"] = filters
	return row


def _doctypes(value: Any) -> list[dict[str, Any]]:
	if not isinstance(value, list) or not 1 <= len(value) <= MAX_DOCTYPES:
		raise ContractError(f"doctypes must contain 1 to {MAX_DOCTYPES} items")
	rows = []
	seen = set()
	series_prefixes = {}
	for item in value:
		if not isinstance(item, Mapping) or not {"name", "fields"} <= set(item) <= {"name", "fields", "icon"}:
			raise ContractError("each doctype must contain exactly name and fields")
		name = _text(item["name"], "doctype name", 2, 60)
		if not DOCTYPE_NAME.fullmatch(name) or name.casefold() in seen:
			raise ContractError(f"invalid or duplicate DocType name {name!r}")
		seen.add(name.casefold())
		if frappe.db.exists("DocType", name):
			raise ContractError(
				f"DocType {name!r} already exists; standard and existing schema is never modified. "
				f"Choose a distinct name for the new DocType (e.g. prefix it with the app's subject, like 'Facility {name}')"
			)
		series_prefixes[series_prefix(name, set(series_prefixes))] = name
		rows.append({"name": name, "fields": _fields(item["fields"], name), **({"icon": item["icon"]} if "icon" in item else {})})
	return rows


def _fields(value: Any, doctype: str) -> list[dict[str, Any]]:
	if not isinstance(value, list) or not 1 <= len(value) <= MAX_FIELDS:
		raise ContractError(f"{doctype} fields must contain 1 to {MAX_FIELDS} items")
	rows = []
	seen = set()
	for item in value:
		allowed = {"label", "fieldname", "fieldtype", "required", "in_list_view", "options", "default"}
		if (
			not isinstance(item, Mapping)
			or set(item) - allowed
			or not {"label", "fieldname", "fieldtype"} <= set(item)
		):
			raise ContractError(f"{doctype} field has missing or unsupported properties")
		label = _text(item["label"], "field label", 1, 80)
		fieldname = item["fieldname"]
		fieldtype = item["fieldtype"]
		if (
			not isinstance(fieldname, str)
			or not FIELDNAME.fullmatch(fieldname)
			or fieldname in RESTRICTED_FIELDS
			or fieldname in seen
		):
			raise ContractError(f"invalid, reserved or duplicate fieldname {fieldname!r} on {doctype}")
		if not isinstance(fieldtype, str) or fieldtype not in FIELD_TYPES:
			raise ContractError(f"fieldtype {fieldtype!r} is not supported")
		seen.add(fieldname)
		required = _bool(item.get("required", False), "required")
		in_list_view = _bool(item.get("in_list_view", False), "in_list_view")
		field = {
			"label": label,
			"fieldname": fieldname,
			"fieldtype": fieldtype,
			"required": required,
			"in_list_view": in_list_view,
		}
		options = item.get("options")
		if fieldtype == "Link":
			field["options"] = _text(options, "Link target", 1, 60)
		elif fieldtype == "Select":
			field["options"] = _select_options(options)
		elif options is not None:
			raise ContractError(
				f"options are only supported for Link and Select fields ({doctype}.{fieldname})"
			)
		if "default" in item:
			field["default"] = _default(item["default"], fieldtype, field.get("options"))
		rows.append(field)
	return rows


def _reports(value: Any, doctypes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
	if not isinstance(value, list) or len(value) > MAX_REPORTS:
		raise ContractError(f"reports must be a list of at most {MAX_REPORTS} items")
	rows, seen = [], set()
	for item in value:
		if not isinstance(item, Mapping) or set(item) != {"name", "doctype", "columns", "filters"}:
			raise ContractError("each report must contain exactly name, doctype, columns and filters")
		name = _text(item["name"], "report name", 1, 140)
		doctype = item["doctype"]
		if name.casefold() in seen or frappe.db.exists("Report", name):
			raise ContractError(
				f"Report {name!r} already exists or is duplicated; app builder is create-only"
			)
		if not isinstance(doctype, str) or doctype not in doctypes:
			raise ContractError(f"report source {doctype!r} must be one of the new DocTypes")
		seen.add(name.casefold())
		allowed_fields = {field["fieldname"] for field in doctypes[doctype]["fields"]} | {
			"name",
			"creation",
			"modified",
			"owner",
		}
		columns = item["columns"]
		if not isinstance(columns, list) or not 1 <= len(columns) <= MAX_COLUMNS:
			raise ContractError(f"{name} columns must contain 1 to {MAX_COLUMNS} fields")
		if any(not isinstance(column, str) or column not in allowed_fields for column in columns):
			raise ContractError(f"{name} columns must name fields on {doctype}")
		filters = _filters(item["filters"], allowed_fields, doctypes[doctype])
		rows.append(
			{"name": name, "doctype": doctype, "columns": list(dict.fromkeys(columns)), "filters": filters}
		)
	return rows


def _filters(value: Any, allowed_fields: set[str], doctype: dict[str, Any]) -> list[list[Any]]:
	if not isinstance(value, list) or len(value) > MAX_FILTERS:
		raise ContractError(f"filters must be a list of at most {MAX_FILTERS} conditions")
	fields = {field["fieldname"]: field for field in doctype["fields"]}
	parsed = []
	for row in value:
		if not isinstance(row, list) or len(row) != 3:
			raise ContractError("each filter must be [fieldname, operator, value]")
		field, operator, operand = row
		if (
			not isinstance(field, str)
			or field not in allowed_fields
			or not isinstance(operator, str)
			or operator not in FILTER_OPERATORS
		):
			raise ContractError("unsupported report filter field or operator")
		field_spec = fields.get(field, {})
		fieldtype = field_spec.get("fieldtype")
		if operator == "before_today":
			if fieldtype != "Date" or operand is not None:
				raise ContractError("before_today requires a Date field and a null operand")
			parsed.append([field, operator, operand])
			continue
		if operator == "timespan":
			if (
				fieldtype not in {"Date", "Datetime"}
				or not isinstance(operand, str)
				or operand not in TIMESPANS
			):
				raise ContractError(
					f"{field} timespan filters require a Date or Datetime field and a supported Frappe timespan"
				)
		elif operator in {"in", "not in"}:
			if not isinstance(operand, list) or len(operand) > 50 or any(not _scalar(v) for v in operand):
				raise ContractError("in filters need a list of at most 50 scalar values")
		elif not _scalar(operand):
			raise ContractError("report filter values must be scalar")
		if fieldtype == "Select":
			options = field_spec["options"].splitlines()
			values = operand if operator in {"in", "not in"} else [operand]
			if any(value != "" and value not in options for value in values):
				raise ContractError(
					f"{field} is a Select field; filter values must match its options: {', '.join(options)}"
				)
		if fieldtype in {"Date", "Datetime"} and operator != "timespan":
			values = operand if operator in {"in", "not in"} else [operand]
			for value in values:
				if value == "":
					continue
				if not isinstance(value, str):
					raise ContractError(f"{field} {fieldtype} filter values must be valid ISO values")
				try:
					parsed_date = (
						date.fromisoformat(value) if fieldtype == "Date" else datetime.fromisoformat(value)
					)
				except ValueError:
					raise ContractError(
						f"{field} {fieldtype} filter values must be valid ISO values"
					) from None
				canonical = parsed_date.isoformat() if fieldtype == "Date" else parsed_date.isoformat(sep=" ")
				if canonical != value:
					raise ContractError(f"{field} {fieldtype} filter values must be valid ISO values")
		parsed.append([field, operator, operand])
	return parsed


def _role(value: Any) -> str:
	role = _text(value, "role", 1, 140)
	if role in FORBIDDEN_ROLES or not frappe.db.exists("Role", role):
		raise ContractError("role must be an existing, non-administrative role selected for this app")
	if frappe.db.get_value("Role", role, "disabled") or not frappe.db.get_value("Role", role, "desk_access"):
		raise ContractError("role must be an enabled Desk role")
	return role


def _select_options(value: Any) -> str:
	if not isinstance(value, str) or not value.strip() or len(value) > 1000:
		raise ContractError("Select fields require newline-separated options")
	options = [line.strip() for line in value.splitlines()]
	if (
		len(options) > 30
		or any(not line or len(line) > 80 for line in options)
		or len(set(options)) != len(options)
	):
		raise ContractError("Select options must be 1 to 30 unique non-empty labels")
	return "\n".join(options)


def _default(value: Any, fieldtype: str, options: str | None) -> Any:
	if not _scalar(value):
		raise ContractError("field defaults must be plain scalar values")
	if fieldtype == "Check" and (type(value) not in {bool, int} or value not in (0, 1, False, True)):
		raise ContractError("Check defaults must be boolean or 0/1")
	if fieldtype == "Int" and type(value) is not int:
		raise ContractError("Int defaults must be integers")
	if fieldtype == "Float" and type(value) not in {int, float}:
		raise ContractError("Float defaults must be numeric")
	if fieldtype in {"Data", "Small Text", "Select", "Link", "Date", "Datetime"} and not isinstance(
		value, str
	):
		raise ContractError(f"{fieldtype} defaults must be strings")
	if fieldtype == "Link" and value:
		raise ContractError("Link defaults are not supported by this builder")
	if fieldtype == "Date" and value not in {"", "Today"}:
		raise ContractError("Date defaults must be 'Today' (or omitted)")
	if fieldtype == "Datetime" and value not in {"", "Now"}:
		raise ContractError("Datetime defaults must be 'Now' (or omitted)")
	if fieldtype == "Select" and value not in options.splitlines():
		raise ContractError("Select default must match an option")
	return value


def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
	if (
		not isinstance(value, str)
		or not minimum <= len(value.strip()) <= maximum
		or any(ord(char) < 32 for char in value)
		or "<" in value
		or ">" in value
	):
		raise ContractError(f"{field} must be plain text of {minimum} to {maximum} characters")
	return value.strip()


def _bool(value: Any, field: str) -> bool:
	if type(value) is not bool:
		raise ContractError(f"{field} must be a boolean")
	return value


def _scalar(value: Any) -> bool:
	if isinstance(value, str):
		return len(value) <= 500 and not any(char in value for char in "<>")
	if isinstance(value, float):
		return math.isfinite(value)
	return value is None or isinstance(value, int | bool)


def series_prefix(name: str, taken: set[str] | frozenset[str] = frozenset()) -> str:
	"""Naming-series prefix for a generated DocType: letters/digits of the name, at most 8, unique among
	``taken`` ("Library Book" and "Library Borrower" both start LIBRARYB; the second becomes LIBRARY2)."""
	base = re.sub(r"[^A-Z0-9]", "", name.upper())[:8] or "REC"
	prefix, n = base, 2
	while prefix in taken:
		prefix = base[: 8 - len(str(n))] + str(n)
		n += 1
	return prefix
