"""JSON Schema, lenient normalization and one-pass structural check for the native app blueprint.

Everything is built from the constants in ``validation`` (field types, operators, home limits), so the schema the
model sees cannot drift from what the validator accepts. The structural check needs no database: it reports every
shape, enum and default problem together with its path and the allowed values; ``validate_blueprint`` then runs the
existing checks that need Frappe (roles, existing DocTypes, Link targets, Select options).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.app_builder import validation as v
from huf.ai.deskai.schema_check import Checker, export, type_ok
from huf.ai.deskai.contracts import SchemaError
from huf.ai.deskai.studio_authoring.blocks._util import array, enum, obj, string
from huf.ai.deskai.studio_authoring.schema import filters_to_triples

_SCALARS = ["string", "integer", "number", "boolean"]
_OPERATORS = sorted(v.FILTER_OPERATORS)
_META_FIELDS = ["name", "creation", "modified", "owner"]
_TRUE = {"1", "true", "yes", "y", "on"}
_FALSE = {"0", "false", "no", "n", "off", ""}


def _triple(home: bool) -> dict[str, Any]:
	ops = [o for o in _OPERATORS if not (home and o == "before_today")]
	note = "[fieldname, operator, value]; operators: " + ", ".join(ops)
	if home:
		note += " (no before_today in home; use a report for overdue)"
	else:
		note += ". before_today needs a Date field and null; timespan needs a Date/Datetime field and e.g. 'this week'"
	return {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "string"}, "description": note, "x-hook": "home_triple" if home else "triple"}


def _home_item(extra: dict[str, Any], required: list[str], home_filters: bool = True) -> dict[str, Any]:
	props = {
		"label": string(60, "plain text, no double quotes"),
		"doctype": string(None, "name of a DocType in this blueprint"),
		"filters": array(_triple(True), 0, v.MAX_FILTERS, "list only"),
		**extra,
	}
	return obj(props, required)


_ICON = string(None, "optional Lucide icon name that fits the domain, e.g. book-open, wrench, receipt, calendar-check; omitted or unknown names get a sensible default")


def blueprint_schema() -> dict[str, Any]:
	field = obj(
		{
			"label": string(80),
			"fieldname": {**string(None, "lowercase snake_case, max 40 chars"), "pattern": v.FIELDNAME.pattern},
			"fieldtype": enum(sorted(v.FIELD_TYPES)),
			"required": {"type": "boolean"},
			"in_list_view": {"type": "boolean"},
			"options": string(None, "Link: target DocType name; Select: options separated by newlines"),
			"default": {**string(None, "Check: 0 or 1; Int/Float: number; Date: 'Today'; Select: one option; others: text"), "x-accepts": _SCALARS},
		},
		["label", "fieldname", "fieldtype"],
	)
	doctype = obj({"name": string(60), "icon": _ICON, "fields": array(field, 1, v.MAX_FIELDS)}, ["name", "fields"])
	report = obj(
		{
			"name": string(140),
			"doctype": string(None, "DocType name from doctypes"),
			"columns": array(string(), 1, v.MAX_COLUMNS, "fieldnames"),
			"filters": array(_triple(False), 0, v.MAX_FILTERS),
		},
		["name", "doctype", "columns", "filters"],
	)
	home = obj(
		{
			"subtitle": string(140, "One plain sentence saying what this desk is for, e.g. 'Issue and return books, and see what is due.'"),
			"primary": _home_item({"open": enum(sorted(v.HOME_OPEN), "new opens a blank form")}, ["label", "doctype", "open"]),
			"actions": array(
				_home_item({"open": enum(sorted(v.HOME_OPEN)), "group": enum(sorted(v.HOME_GROUPS))}, ["label", "doctype", "open", "group"]),
				0,
				v.MAX_HOME_ACTIONS,
			),
			"lists": array(_home_item({}, ["label", "doctype"]), 0, v.MAX_HOME_LISTS),
			"counts": array(_home_item({}, ["label", "doctype"]), 0, v.MAX_HOME_COUNTS),
			"landing": {"type": "boolean", "description": "Make this the Librarian-style landing page; only for site-created roles"},
		},
		[],
		"Optional typed home page.",
	)
	return obj(
		{
			"title": {**string(80, "workspace title: letters, numbers, spaces, hyphens"), "pattern": v.WORKSPACE_TITLE.pattern},
			"role": string(140, "existing enabled staff Role"),
			"icon": _ICON,
			"doctypes": array(doctype, 1, v.MAX_DOCTYPES),
			"reports": array(report, 0, v.MAX_REPORTS),
			"home": home,
		},
		["title", "role", "doctypes", "reports"],
		"Native app blueprint. Unknown keys are rejected.",
	)


def published_blueprint_schema() -> dict[str, Any]:
	return export(blueprint_schema())


# --------------------------------------------------------------------------- normalization
def _flag(value: Any) -> Any:
	if isinstance(value, str) and value.strip().lower() in _TRUE | _FALSE:
		return value.strip().lower() in _TRUE
	if type(value) is int and value in (0, 1):
		return bool(value)
	return value


_INT_TEXT = re.compile(r"-?[0-9]+")


def normalize_default(fieldtype: Any, value: Any) -> Any:
	"""Harmless spellings of a default: Check '0'/'1'/'true'/bool become 0/1, Date 'today' becomes 'Today'."""
	if fieldtype == "Check":
		flag = _flag(value)
		return int(flag) if isinstance(flag, bool) else value
	if fieldtype == "Date" and isinstance(value, str) and value.strip().lower() == "today":
		return "Today"
	if fieldtype == "Datetime" and isinstance(value, str) and value.strip().lower() == "now":
		return "Now"
	if fieldtype == "Int" and isinstance(value, str) and _INT_TEXT.fullmatch(value.strip()):
		return int(value)
	return value


_NULLISH = {"", "null", "none", "nil", "n/a"}


def _normalize_before_today(filters: Any) -> Any:
	"""before_today takes no operand: '', 'null', [] or a missing third item all mean null."""
	if not isinstance(filters, list):
		return filters
	out = []
	for row in filters:
		if isinstance(row, list) and len(row) in (2, 3) and row[1:2] == ["before_today"]:
			operand = row[2] if len(row) == 3 else None
			if operand == [] or (isinstance(operand, str) and operand.strip().lower() in _NULLISH):
				operand = None
			row = [row[0], "before_today", operand]
		out.append(row)
	return out


def normalize_blueprint(value: Any) -> Any:
	if not isinstance(value, Mapping):
		return value
	spec = copy.deepcopy(dict(value))
	for doctype in spec.get("doctypes") if isinstance(spec.get("doctypes"), list) else []:
		for field in doctype.get("fields", []) if isinstance(doctype, dict) and isinstance(doctype.get("fields"), list) else []:
			if not isinstance(field, dict):
				continue
			for key in ("required", "in_list_view"):
				if key in field:
					field[key] = _flag(field[key])
			if "default" in field:
				field["default"] = normalize_default(field.get("fieldtype"), field["default"])
	for report in spec.get("reports") if isinstance(spec.get("reports"), list) else []:
		if isinstance(report, dict):
			report["filters"] = _normalize_before_today(filters_to_triples(report["filters"])) if "filters" in report else []
	home = spec.get("home")
	if isinstance(home, dict):
		items = [home.get("primary")] + [row for key in ("actions", "lists", "counts") for row in (home.get(key) if isinstance(home.get(key), list) else [])]
		for item in items:
			if isinstance(item, dict) and "filters" in item:
				item["filters"] = filters_to_triples(item["filters"])
	return spec


# --------------------------------------------------------------------------- structural check
def check_blueprint(value: Any) -> None:
	checker = Checker({"triple": _triple_check(False), "home_triple": _triple_check(True)})
	checker.check(value, blueprint_schema())
	if isinstance(value, Mapping):
		_semantic(value, checker)
	if checker.errors:
		raise SchemaError(checker.errors)


def _triple_check(home: bool):
	def check(value: Any, path: str, checker: Checker) -> None:
		if not isinstance(value, list) or len(value) != 3:
			checker.add(path, f"expected [fieldname, operator, value], got {value!r}")
			return
		field, operator, operand = value
		if not isinstance(field, str):
			checker.add(f"{path}[0]", f"field must be a fieldname string, got {field!r}")
		if not isinstance(operator, str) or operator not in v.FILTER_OPERATORS:
			checker.add(f"{path}[1]", f"got {operator!r}; allowed: {', '.join(_OPERATORS)}")
		elif home and operator == "before_today":
			checker.add(f"{path}[1]", "before_today is not allowed in home filters; put overdue work in a report, or filter home by status or a timespan")
		elif operator in {"in", "not in"} and not isinstance(operand, list):
			checker.add(f"{path}[2]", f"operator {operator!r} needs a list, got {operand!r}")

	return check


def _rows(value: Any) -> list:
	return value if isinstance(value, list) else []


def _semantic(spec: Mapping, checker: Checker) -> None:
	"""Database-free meaning checks, so one response lists them all. Malformed parts are skipped (already reported)."""
	_check_icons(spec, checker)
	fields_by_doctype: dict[str, dict[str, Mapping]] = {}
	for i, doctype in enumerate(_rows(spec.get("doctypes"))):
		if not isinstance(doctype, Mapping) or not isinstance(doctype.get("name"), str):
			continue
		fields = [f for f in _rows(doctype.get("fields")) if isinstance(f, Mapping)]
		fields_by_doctype[doctype["name"]] = {f["fieldname"]: f for f in fields if isinstance(f.get("fieldname"), str)}
		for j, field in enumerate(_rows(doctype.get("fields"))):
			if isinstance(field, Mapping) and field.get("fieldtype") in v.FIELD_TYPES:
				_check_field(field, f"doctypes[{i}].fields[{j}]", checker)
	names = ", ".join(fields_by_doctype)
	for i, report in enumerate(_rows(spec.get("reports"))):
		if not isinstance(report, Mapping) or not isinstance(report.get("doctype"), str):
			continue
		path = f"reports[{i}]"
		fields = fields_by_doctype.get(report["doctype"])
		if fields is None:
			checker.add(f"{path}.doctype", f"got {report['doctype']!r}; allowed: {names}")
			continue
		allowed = {*fields, *_META_FIELDS}
		for k, column in enumerate(_rows(report.get("columns"))):
			if isinstance(column, str) and column not in allowed:
				checker.add(f"{path}.columns[{k}]", f"got {column!r}; allowed fields of {report['doctype']}: {', '.join(sorted(allowed))}")
		_check_filters(report.get("filters"), fields, allowed, f"{path}.filters", checker)
	home = spec.get("home") if isinstance(spec.get("home"), Mapping) else {}
	rows = [("primary", home["primary"])] if isinstance(home.get("primary"), Mapping) else []
	rows += [(f"{key}[{n}]", row) for key in ("actions", "lists", "counts") for n, row in enumerate(_rows(home.get(key))) if isinstance(row, Mapping)]
	for where, row in rows:
		path = f"home.{where}"
		fields = fields_by_doctype.get(row.get("doctype")) if isinstance(row.get("doctype"), str) else None
		if fields is None:
			if isinstance(row.get("doctype"), str):
				checker.add(f"{path}.doctype", f"got {row['doctype']!r}; allowed: {names}")
			continue
		if row.get("open") == "new" and row.get("filters"):
			checker.add(f"{path}.filters", "filters are only allowed with open 'list'")
		_check_filters(row.get("filters"), fields, {*fields, *_META_FIELDS}, f"{path}.filters", checker)


def _check_filters(filters: list, fields: Mapping, allowed: set, path: str, checker: Checker) -> None:
	for index, condition in enumerate(_rows(filters)):
		if not isinstance(condition, list) or len(condition) != 3 or not isinstance(condition[0], str):
			continue
		field, operator, operand = condition
		if field not in allowed:
			checker.add(f"{path}[{index}][0]", f"got {field!r}; allowed fields: {', '.join(sorted(allowed))}")
			continue
		fieldtype = fields.get(field, {}).get("fieldtype")
		if operator == "before_today" and (fieldtype != "Date" or operand is not None):
			checker.add(f"{path}[{index}]", "before_today needs a Date field and a null value: [field, 'before_today', null]")
		elif operator == "timespan" and (fieldtype not in {"Date", "Datetime"} or operand not in v.TIMESPANS):
			checker.add(f"{path}[{index}]", f"timespan needs a Date/Datetime field and one of: {', '.join(sorted(v.TIMESPANS))}")


def _check_field(field: Mapping, path: str, checker: Checker) -> None:
	fieldtype = field["fieldtype"]
	options = field.get("options")
	if fieldtype in {"Link", "Select"} and not isinstance(options, str):
		checker.add(f"{path}.options", f"{fieldtype} fields need options ({'a DocType name' if fieldtype == 'Link' else 'options separated by newlines'})")
	elif fieldtype not in {"Link", "Select"} and options is not None:
		checker.add(f"{path}.options", f"options are only for Link and Select fields; remove it from this {fieldtype} field")
	if "default" not in field:
		return
	value = field["default"]
	good = {
		"Check": lambda: type(value) is int and value in (0, 1),
		"Int": lambda: type(value) is int,
		"Float": lambda: type_ok(value, "number"),
		"Link": lambda: value == "",
		"Date": lambda: value in {"", "Today"},
		"Datetime": lambda: value in {"", "Now"},
	}.get(fieldtype, lambda: isinstance(value, str))
	hint = {
		"Check": "0 or 1",
		"Int": "an integer",
		"Float": "a number",
		"Link": "empty (Link defaults are not supported)",
		"Date": "'Today' (or omit the default)",
		"Datetime": "'Now' (or omit the default)",
	}.get(fieldtype, "text")
	if not good():
		checker.add(f"{path}.default", f"got {value!r}; a {fieldtype} default must be {hint}")


def _check_icons(spec: Mapping, checker: Checker) -> None:
	"""An icon, when given, must be one the desk can draw (see ``icons``)."""
	from huf.ai.deskai.app_builder import icons

	places = [("icon", spec)] + [(f"doctypes[{i}].icon", d) for i, d in enumerate(_rows(spec.get("doctypes"))) if isinstance(d, Mapping)]
	for path, holder in places:
		if "icon" in holder and (problem := icons.icon_problem(holder["icon"])):
			checker.add(path, problem)
