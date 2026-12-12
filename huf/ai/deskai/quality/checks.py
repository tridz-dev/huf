"""Deterministic static quality checks over compiled output. No browser, no network.

Each check returns findings: {check, severity, where, message, fix}. The Studio checks read the
compiled native block tree; the blueprint checks read a validated native app blueprint.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

MAX_STAT_CARDS = 4
MAX_PHONE_COLUMNS = 3
MAX_ROUTE_CONTROLS = 2
_BARE = re.compile(r"^\s*\{\{\s*dataItem\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}\s*$")
_DATE_NAME = re.compile(r"(^|_)(date|on|at|due|creation|modified|start|end)($|_)")
_CONTROLS = {"Button"}


def finding(check: str, where: str, message: str, fix: str, severity: str = "warn") -> dict[str, str]:
	return {"check": check, "severity": severity, "where": where, "message": message, "fix": fix}


def summarize(findings: list[dict]) -> dict[str, Any]:
	return {"findings": findings, "count": len(findings), "repair_suggested": bool(findings)}


def _walk(nodes: Iterable[dict], path: tuple = ()):
	for node in nodes or []:
		if isinstance(node, dict):
			yield node, path
			yield from _walk(node.get("children") or [], (*path, node))


def _props(node: dict) -> dict:
	return node.get("componentProps") or {}


def _is_control(node: dict) -> bool:
	return node.get("componentName") in _CONTROLS or bool(node.get("isStudioComponent"))


def _in_nav(path: tuple) -> bool:
	return any(p.get("originalElement") in {"nav", "aside"} or "nav" in str(p.get("componentId", "")) for p in path)


def _sentence_case_bad(text: str) -> bool:
	words = [w for w in text.split() if w.isalpha()]
	if len(words) < 3 or len(words) != len(text.split()):
		return False
	rest = words[1:]
	capped = [w for w in rest if w[0].isupper() and (len(w) == 1 or not w.isupper())]
	return len(capped) == len(rest) and len(capped) >= 2


def _tracks(template: str) -> int:
	depth, count, token = 0, 0, False
	for ch in template.strip():
		if ch == "(":
			depth += 1
		elif ch == ")":
			depth -= 1
		if ch == " " and depth == 0:
			token = False
			continue
		if not token:
			count += 1
			token = True
	return count


# ----------------------------------------------------------------------------- Studio checks
def check_compiled_page(
	blocks: list[dict],
	*,
	route: str = "",
	field_types: dict[str, str] | None = None,
	max_phone_columns: int = MAX_PHONE_COLUMNS,
) -> list[dict]:
	"""Run every static check on one page's compiled block tree."""
	where = route or "page"
	field_types = field_types or {}
	nodes = list(_walk(blocks))
	out: list[dict] = []

	if not any(n.get("originalElement") == "header" or (_props(n).get("tag") == "h1") for n, _ in nodes):
		out.append(finding("page_header", where, "The page has no header or h1 title.", "Start the layout with a page_header block."))

	solid = [n for n, _ in nodes if _is_control(n) and _props(n).get("variant") == "solid"]
	if len(solid) != 1:
		out.append(
			finding(
				"primary_action",
				where,
				f"The page has {len(solid)} primary actions; it needs exactly one.",
				"Keep one solid primary action (the page_header primary_action) and make the rest outline or subtle."
				if solid
				else "Give the page_header a primary_action so the page has one clear next step.",
			)
		)

	for node, _ in nodes:
		text = _props(node).get("text")
		match = _BARE.match(text) if isinstance(text, str) else None
		if not match:
			continue
		field = match.group(1)
		ftype = field_types.get(field)
		if ftype == "Link":
			out.append(
				finding(
					"link_title",
					f"{where}:{node.get('componentId')}",
					f"Link field '{field}' is shown as a raw record ID.",
					"Show it through a data_table column (which joins the title) or choose a human-readable field.",
				)
			)
		elif ftype in {"Date", "Datetime"} or (ftype is None and _DATE_NAME.search(field)):
			out.append(
				finding(
					"raw_date",
					f"{where}:{node.get('componentId')}",
					f"Date field '{field}' is shown as a raw ISO value.",
					"Use a data_table column with kind 'date' so it renders as '3 Jan 2026'.",
				)
			)

	empties = [
		n for n, _ in nodes if isinstance(n.get("visibilityCondition"), str) and ".length === 0" in n["visibilityCondition"]
	]
	for node, _ in nodes:
		if node.get("componentName") != "Repeater":
			continue
		data = str(_props(node).get("data", ""))
		resource = re.search(r"\{\{\s*(\w+)\.data", data)
		name = resource.group(1) if resource else None
		matched = [e for e in empties if name and f"{name}.data" in e["visibilityCondition"]]
		cid = f"{where}:{node.get('componentId')}"
		if not matched:
			out.append(
				finding(
					"empty_state",
					cid,
					"This list has no empty state with a next action.",
					"Use a data_table with an empty state and a cta action instead of a bare record_list.",
				)
			)
		elif not any(_is_control(n) for e in matched for n, _ in _walk([e])):
			out.append(
				finding("empty_state", cid, "The empty state has no next action.", "Add a cta action to the table's empty state.")
			)

	routes: dict[str, int] = {}
	for node, path in nodes:
		route_ = _props(node).get("route")
		if _is_control(node) and isinstance(route_, str) and not _in_nav(path) and not any(p.get("componentName") == "Repeater" for p in path):
			routes[route_] = routes.get(route_, 0) + 1
	for target, count in routes.items():
		if count > MAX_ROUTE_CONTROLS:
			out.append(
				finding(
					"duplicate_destination",
					where,
					f"{count} controls on this page lead to {target}.",
					"Keep at most two controls per destination; remove the repeats.",
				)
			)

	for node, _ in nodes:
		if str(node.get("componentId", "")).startswith("stats-"):
			cards = len(node.get("children") or [])
			if cards > MAX_STAT_CARDS:
				out.append(
					finding("stat_cards", where, f"{cards} stat cards; the limit is {MAX_STAT_CARDS}.", f"Keep the {MAX_STAT_CARDS} most important counts.")
				)

	for node, _ in nodes:
		label = _props(node).get("label") if _is_control(node) else _props(node).get("text")
		if isinstance(label, str) and "{{" not in label and _sentence_case_bad(label):
			out.append(
				finding("sentence_case", f"{where}:{node.get('componentId')}", f"'{label}' is not sentence case.", f"Write it as '{label[0] + label[1:].lower()}'.")
			)

	for node, _ in nodes:
		phone = {**(node.get("tabletStyles") or {}), **(node.get("mobileStyles") or {})}
		base = (node.get("baseStyles") or {}).get("gridTemplateColumns")
		template = phone.get("gridTemplateColumns", base)
		if isinstance(template, str) and _tracks(template) > max_phone_columns and (
			"gridTemplateColumns" in phone or not (node.get("tabletStyles") or {}).get("display") == "none"
		):
			out.append(
				finding(
					"phone_columns",
					f"{where}:{node.get('componentId')}",
					f"{_tracks(template)} columns in a row on phone; the limit is {max_phone_columns}.",
					"Set a phone gridTemplateColumns with fewer tracks, or fold the extra columns into a meta line.",
				)
			)
	return out


def field_types_for_plan(plan: dict) -> dict[str, str]:
	"""Best effort fieldname -> fieldtype across the plan's bindings, from live DocType meta."""
	types: dict[str, str] = {}
	try:
		import frappe

		for binding in plan.get("bindings", []):
			meta = frappe.get_meta(binding["doctype"])
			for field in binding.get("fields", []):
				df = meta.get_field(field)
				if df is not None:
					types.setdefault(field, df.fieldtype)
	except Exception:  # noqa: BLE001 - checks must never block a proposal
		return types
	return types


def check_studio_plan(plan: dict, field_types: dict[str, str] | None = None) -> list[dict]:
	"""Compile a validated typed plan and check every page. Legacy outline plans have no data to check."""
	if not isinstance(plan, dict) or plan.get("version") != 2:
		return []
	from huf.ai.deskai.studio_authoring.layout import compile_plan

	types = field_types if field_types is not None else field_types_for_plan(plan)
	findings: list[dict] = []
	for page in compile_plan(plan):
		findings += check_compiled_page(page["blocks"], route=page["route"], field_types=types)
	return findings + check_unset_select_values_plan(plan)


def _options(raw: Any) -> list[str]:
	return [o.strip() for o in str(raw or "").split("\n") if o.strip()]


def _unset_finding(where: str, doctype: str, field: str, value: Any) -> dict[str, str]:
	return finding(
		"unset_status_value",
		where,
		f"Filters on {doctype}.{field} = '{value}', a value no action or default ever sets, so it matches nothing.",
		"Filter on a value the app sets, or for overdue work use a date mechanism "
		"(report before_today, data_table overdue flag, schedule overdue).",
	)


def check_unset_select_values_plan(plan: dict) -> list[dict]:
	"""Studio plan: '=' filters on Select values that no transition/set_field/create_doc default or field default sets."""
	out: list[dict] = []
	reachable: dict[tuple[str, str], set] = {}
	for action in plan.get("actions", []):
		field = action.get("field")
		if action.get("kind") == "transition" and field:
			reachable.setdefault((action["doctype"], field), set()).add(action.get("to"))
		elif action.get("kind") == "set_field" and field:
			reachable.setdefault((action["doctype"], field), set()).add(action.get("value"))
		elif action.get("kind") == "create_doc":
			for name, value in (action.get("defaults") or {}).items():
				reachable.setdefault((action["doctype"], name), set()).add(value)
	try:
		import frappe
	except Exception:  # noqa: BLE001
		return out
	for binding in plan.get("bindings", []):
		for condition in binding.get("filters", []):
			if not isinstance(condition, list) or len(condition) != 3 or condition[1] != "=":
				continue
			field, _, value = condition
			try:
				df = frappe.get_meta(binding["doctype"]).get_field(field)
			except Exception:  # noqa: BLE001 - checks never block
				continue
			if df is None or df.fieldtype != "Select" or not isinstance(value, str):
				continue
			options = _options(df.options)
			settable = set(reachable.get((binding["doctype"], field), set()))
			settable.add(df.default or (options[0] if options else None))
			if value not in settable:
				out.append(_unset_finding(f"binding:{binding['id']}", binding["doctype"], field, value))
	return out


def check_unset_select_values_blueprint(blueprint: dict) -> list[dict]:
	"""Native blueprint: home count/list filters on a Select value other than its default (workflow-free apps
	have no action that sets a non-default status), where the value names a time-derived state (overdue...)."""
	out: list[dict] = []
	doctypes = {d["name"]: d for d in blueprint.get("doctypes", [])}
	home = blueprint.get("home") or {}
	for key in ("lists", "counts"):
		for item in home.get(key, []):
			fields = {f["fieldname"]: f for f in doctypes.get(item.get("doctype"), {}).get("fields", [])}
			for condition in item.get("filters") or []:
				if len(condition) != 3 or condition[1] != "=" or condition[0] not in fields:
					continue
				field = fields[condition[0]]
				options = _options(field.get("options"))
				default = field.get("default") or (options[0] if options else None)
				if field["fieldtype"] == "Select" and condition[2] != default and _TIME_STATE.search(str(condition[2])):
					out.append(_unset_finding(f"home:{item['label']}", item["doctype"], condition[0], condition[2]))
	return out


_TIME_STATE = re.compile(r"overdue|late|expired|lapsed|past due", re.I)


# ------------------------------------------------------------------------- native blueprint
def check_blueprint(blueprint: dict) -> list[dict]:
	"""Checks over a validated native app blueprint (forms, reports, home)."""
	out: list[dict] = []
	home = blueprint.get("home") or {}
	doctypes = {d["name"]: d for d in blueprint.get("doctypes", [])}
	if home:
		primaries = ([home["primary"]] if home.get("primary") else [])
		if len(primaries) != 1:
			out.append(finding("primary_action", "home", "The home page has no primary action.", "Add home.primary: the one thing staff do most."))
		if len(home.get("counts", [])) > MAX_STAT_CARDS:
			out.append(finding("stat_cards", "home", f"More than {MAX_STAT_CARDS} count cards.", f"Keep {MAX_STAT_CARDS} counts."))
		labels = [home["primary"]] if home.get("primary") else []
		labels += home.get("actions", []) + home.get("lists", []) + home.get("counts", [])
		for item in labels:
			if _sentence_case_bad(item["label"]):
				out.append(finding("sentence_case", f"home:{item['label']}", f"'{item['label']}' is not sentence case.", "Capitalize only the first word."))
		targets: dict[tuple, int] = {}
		for item in ([home["primary"]] if home.get("primary") else []) + home.get("actions", []):
			key = (item["doctype"], item.get("open"), str(item.get("filters")))
			targets[key] = targets.get(key, 0) + 1
		for key, count in targets.items():
			if count > MAX_ROUTE_CONTROLS:
				out.append(finding("duplicate_destination", "home", f"{count} home controls open the same place ({key[0]}).", "Remove the repeats."))
		if home.get("lists") and not (home.get("primary") or home.get("actions")):
			out.append(
				finding(
					"empty_state",
					"home",
					"Home lists have no next action when they are empty.",
					"Add a primary action that creates the first record.",
				)
			)
	for report in blueprint.get("reports", []):
		source = doctypes.get(report.get("doctype"), {})
		fields = {f["fieldname"]: f for f in source.get("fields", [])}
		for column in report.get("columns", []):
			field = fields.get(column)
			if not field:
				continue
			if field["fieldtype"] == "Link":
				target = doctypes.get(field.get("options"))
				if target is None or not _has_title(target):
					out.append(
						finding(
							"link_title",
							f"report:{report['name']}",
							f"Column '{column}' is a Link without a readable title; staff see record IDs.",
							"Give the linked DocType a Data field (such as a name or title) to use as its title.",
						)
					)
	return out + check_unset_select_values_blueprint(blueprint)


def _has_title(doctype: dict) -> bool:
	if doctype.get("title_field"):
		return True
	return any(f["fieldtype"] == "Data" for f in doctype.get("fields", []))
