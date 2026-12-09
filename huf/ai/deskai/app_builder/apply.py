"""Create validated custom DocTypes, Report Builder records and a workspace."""

# ruff: noqa: BLE001, TRY003

from __future__ import annotations

import copy
import json
import re
import uuid
from typing import Any
from urllib.parse import quote, urlencode

import frappe

from huf.ai.deskai.app_builder import home as home_compiler
from huf.ai.deskai.app_builder.relative_reports import persist_relative_report
from huf.ai.deskai.app_builder.validation import MAX_HOME_COUNTS, MAX_HOME_LISTS, validate_blueprint
from huf.ai.deskai.contracts import ContractError


def apply_blueprint(spec: dict) -> dict[str, Any]:
	"""Persist a new app bundle; report irreversible partial DDL explicitly."""
	blueprint = validate_blueprint(spec)
	preflight(blueprint)
	module = blueprint["title"]
	created: dict[str, list[str]] = {
		"modules": [],
		"doctypes": [],
		"reports": [],
		"custom_blocks": [],
		"number_cards": [],
		"workspaces": [],
	}
	current = "preflight"
	try:
		if not frappe.db.exists("Module Def", module):
			current = f"Module {module}"
			# custom=1 makes the site the owner; app_name stays empty so the module is not
			# placed into (or removed with) any installed app's dock.
			frappe.get_doc({"doctype": "Module Def", "module_name": module, "custom": 1}).insert()
			created["modules"].append(module)
		for row in blueprint["doctypes"]:
			current = f"DocType {row['name']}"
			_doc_type(row, blueprint["role"], module, {d["name"]: d for d in blueprint["doctypes"]}).insert()
			frappe.clear_cache(doctype=row["name"])
			created["doctypes"].append(row["name"])
		for row in blueprint["reports"]:
			current = f"Report {row['name']}"
			builder = persist_relative_report if _is_relative_report(row) else _report
			builder(row, blueprint["role"], module).insert()
			created["reports"].append(row["name"])
		parts = None
		if blueprint.get("home"):
			current = "Home page"
			parts = _home_parts(blueprint, created)
		current = f"Workspace {blueprint['title']}"
		_save_workspace(blueprint, parts)
		register_generated_workspace(blueprint["title"])
		created["workspaces"].append(blueprint["title"])
		landing = None
		if blueprint.get("home", {}).get("landing"):
			current = f"Landing page for role {blueprint['role']}"
			landing = _set_landing(blueprint["role"], f"/desk/{home_compiler.slug(module)}")
		return {
			"status": "created",
			"title": blueprint["title"],
			"label": blueprint["title"],
			"role": blueprint["role"],
			"landing": landing,
			"route": f"/app/{blueprint['title'].lower().replace(' ', '-')}",
			**created,
		}
	except Exception as exc:
		prior = ", ".join([name for names in created.values() for name in names]) or "none"
		raise ContractError(
			f"Blueprint partially applied; created: {prior}; failed at {current} ({type(exc).__name__}). "
			"DocType schema changes may persist; do not retry without reviewing the site."
		) from None


def landing_decision(role: str, route: str) -> dict[str, Any]:
	"""Decide (without writing) whether the role can land on the app, with a plain-language reason."""
	previous = (frappe.db.get_value("Role", role, ["home_page"]) or (None,))
	previous = previous[0] if isinstance(previous, (tuple, list)) else previous
	if _is_app_owned_role(role):
		return {
			"status": "skipped",
			"reason": "standard role",
			"message": f"Landing not set: {role} is a standard role shared with other apps, so its home page is left alone.",
			"route": route,
		}
	if previous and previous != route:
		return {
			"status": "skipped",
			"reason": "role already has a home page",
			"message": f"Landing not set: {role} already lands on {previous}.",
			"previous": previous,
		}
	return {"status": "set", "route": route, "previous": previous}


_BUILTIN_ROLES = frozenset(
	{"Administrator", "Guest", "All", "System Manager", "Desk User", "Website Manager", "Report Manager"}
)


def _is_app_owned_role(role: str) -> bool:
	"""True for roles shipped by Frappe or an installed app (never repointed).

	Site-created roles are usually is_custom=0 too, so ownership is decided by use: built-in roles,
	or roles granted by a DocPerm on any standard (non-custom) DocType.
	"""
	if role in _BUILTIN_ROLES:
		return True
	parents = frappe.get_all("DocPerm", filters={"role": role}, pluck="parent", limit_page_length=0)
	if not parents:
		return False
	return bool(frappe.get_all("DocType", filters={"name": ["in", parents], "custom": 0}, limit=1, pluck="name"))


def preflight(blueprint: dict) -> None:
	"""Check permissions and name clashes before anything is created."""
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


def _set_landing(role: str, route: str) -> dict[str, Any]:
	"""Point a role at the app only when the role is site-owned and not already landing elsewhere.

	Role.home_page redirects every holder of the role, so a shared or standard role (e.g. an
	ERPNext role) is never repointed. The previous value is returned so the change can be undone.
	"""
	decision = landing_decision(role, route)
	if decision["status"] == "set":
		frappe.db.set_value("Role", role, "home_page", route)
	return decision


def _require_builder() -> None:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if user != "Administrator" or not frappe.has_permission("DocType", "create"):
		frappe.throw("Administrator permission is required to create DocTypes", frappe.PermissionError)
	for doctype in ("Report", "Workspace", "Module Def", "Custom HTML Block", "Number Card"):
		frappe.has_permission(doctype, "create", throw=True)


def _first_data(fields: list[dict[str, Any]]) -> str | None:
	return next((f["fieldname"] for f in fields if f["fieldtype"] == "Data"), None)


def _title_field(row: dict[str, Any], fields: list[dict[str, Any]], doctypes: dict[str, Any]) -> str | None:
	"""Pick a readable title_field; a Link-only DocType gets a hidden Data ``title`` via fetch_from.

	Frappe accepts any fieldname as title_field, but a Link field would show the raw linked ID.
	fetch_from copies the linked record's own title into a Data field on save, the native way to
	build a title (no custom code). Appends the field to ``fields`` when needed.
	"""
	if data := _first_data(fields):
		return data
	taken = {f["fieldname"] for f in fields}
	for field in fields:
		if field["fieldtype"] != "Link":
			continue
		target = doctypes.get(field.get("options"))
		source = _first_data([_plain(f) for f in target["fields"]]) if target else None
		if source:
			name = next(n for n in ("title", "record_title") if n not in taken)
			fields.append(
				{
					"fieldname": name,
					"label": "Title",
					"fieldtype": "Data",
					"hidden": 1,
					"read_only": 1,
					"fetch_from": f"{field['fieldname']}.{source}",
				}
			)
			return name
	return None


def _plain(field: dict[str, Any]) -> dict[str, Any]:
	return {"fieldname": field["fieldname"], "fieldtype": field["fieldtype"]}


def _doc_type(row: dict[str, Any], role: str, module: str, doctypes: dict[str, Any] | None = None):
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
	title_field = _title_field(row, fields, doctypes or {})
	prefix = re.sub(r"[^A-Z0-9]", "", row["name"].upper())[:8] or "REC"
	return frappe.get_doc(
		{
			"doctype": "DocType",
			"name": row["name"],
			"custom": 1,
			"module": module,
			"engine": "InnoDB",
			"autoname": f"format:{prefix}-{{####}}",
			"title_field": title_field,
			"show_title_field_in_link": int(bool(title_field)),
			"sort_field": "modified",
			"sort_order": "DESC",
			"track_changes": 1,
			"fields": fields,
			"permissions": [{"role": role, "read": 1, "write": 1, "create": 1, "delete": 0, "report": 1}],
		}
	)


def _is_relative_report(row: dict) -> bool:
	return any(operator == "before_today" for _, operator, _ in row["filters"])


def _report(row: dict[str, Any], role: str, module: str):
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
			"module": module,
			"report_type": "Report Builder",
			"is_standard": "No",
			"json": json.dumps(settings, ensure_ascii=False, separators=(",", ":")),
			"roles": [{"role": role}],
		}
	)


def _unique_name(doctype: str, name: str, fallback_prefix: str) -> str:
	if not frappe.db.exists(doctype, name):
		return name
	prefixed = f"{fallback_prefix} {name}"
	suffix = 2
	candidate = prefixed
	while frappe.db.exists(doctype, candidate):
		candidate = f"{prefixed} {suffix}"
		suffix += 1
	return candidate


def _home_parts(blueprint: dict[str, Any], created: dict[str, list[str]]) -> dict[str, Any]:
	"""Insert the hero block (stats, lists and links render inside it) and return the workspace parts."""
	parts: dict[str, Any] = {"block": insert_home_block(blueprint)}
	created["custom_blocks"].append(parts["block"])
	return parts


def _hero_links(blueprint: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
	"""Report and record links the hero renders (what the native Reports/Records tiles used to be)."""
	seen_labels, seen_hrefs = _home_destinations(blueprint["home"])
	records = [
		{"label": d["name"], "href": _slug_href(d["name"])}
		for d in blueprint["doctypes"]
		if _slug_href(d["name"]) not in seen_hrefs
	]
	reports = []
	for report in blueprint["reports"]:
		if report["name"].strip().lower() in seen_labels:
			continue
		if _is_relative_report(report):
			target = "/desk/huf_relative_report?" + urlencode({"report_id": report["name"]})
		else:
			target = "/desk/query-report/" + quote(report["name"])
		reports.append({"label": display_label(report["name"]), "href": target})
	return reports, records


MIN_HOME_COUNTS = 3
MIN_HOME_LISTS = 2


def _fill_home_depth(blueprint: dict[str, Any]) -> dict[str, Any]:
	"""Return a copy of home topped up to a few counts and lists; the approved blueprint is untouched."""
	home = copy.deepcopy(blueprint["home"])
	names = [d["name"] for d in blueprint["doctypes"]]
	counts, lists = home.setdefault("counts", []), home.setdefault("lists", [])
	labels = {str(i.get("label", "")).strip().lower() for i in counts + lists}
	counted = {i["doctype"] for i in counts}
	for name in names:
		if len(counts) >= min(MIN_HOME_COUNTS, MAX_HOME_COUNTS):
			break
		label = display_label(name, "DocType")
		if name in counted or label.lower() in labels:
			continue
		counts.append({"label": label, "doctype": name})
		counted.add(name)
		labels.add(label.lower())
	primary = home.get("primary")
	order = ([primary["doctype"]] if primary and primary.get("doctype") in names else []) + names
	listed = {i["doctype"] for i in lists}
	for name in order:
		if len(lists) >= min(MIN_HOME_LISTS, MAX_HOME_LISTS):
			break
		label = f"Recently updated {display_label(name, 'DocType').lower()}"
		if name in listed or label.lower() in labels:
			continue
		lists.append({"label": label, "doctype": name})
		listed.add(name)
		labels.add(label.lower())
	return home


def insert_home_block(blueprint: dict[str, Any]) -> str:
	home, title, role = _fill_home_depth(blueprint), blueprint["title"], blueprint["role"]
	name = _unique_name("Custom HTML Block", f"{title} Home", title)
	lists = [_list_config(item, blueprint) for item in home.get("lists", [])]
	counts = [home_compiler.count_config(item) for item in home.get("counts", [])]
	reports, records = _hero_links(blueprint)
	frappe.get_doc(
		{
			"doctype": "Custom HTML Block",
			"name": name,
			"html": home_compiler.render_hero(home, lists, counts, reports, records, title=title),
			"style": home_compiler.HERO_CSS,
			"script": home_compiler.HERO_SCRIPT if lists or counts else "",
			"roles": [{"role": role}],
			"private": 0,
		}
	).insert()
	return name


def _list_config(item: dict[str, Any], blueprint: dict[str, Any]) -> dict[str, Any]:
	row = next((d for d in blueprint["doctypes"] if d["name"] == item["doctype"]), None)
	fields = [_plain(f) | {"label": f["label"], "options": f.get("options")} for f in row["fields"]] if row else []
	title_field = _title_field(row, fields, {d["name"]: d for d in blueprint["doctypes"]}) if row else None
	primary = blueprint["home"].get("primary")
	label = primary["label"] if primary and primary["doctype"] == item["doctype"] and primary.get("open") == "new" else f"New {item['doctype']}"
	by_name = {d["name"]: d for d in blueprint["doctypes"]}
	links = {}
	for f in row["fields"] if row else []:
		target = by_name.get(f.get("options")) if f["fieldtype"] == "Link" else None
		if target and (src := _first_data([_plain(x) for x in target["fields"]])):
			links[f["fieldname"]] = src
	return home_compiler.list_config(item, fields, title_field, label, links)


GENERATED_KEY = "huf_generated_workspaces"


def generated_workspaces() -> list[str]:
	"""Names of workspaces written by the app builder (site default, no schema; read by Desk boot)."""
	try:
		return json.loads(frappe.db.get_default(GENERATED_KEY) or "[]")
	except ValueError:
		return []


def register_generated_workspace(name: str) -> None:
	names = generated_workspaces()
	if name not in names:
		frappe.db.set_default(GENERATED_KEY, json.dumps([*names, name]))


def _save_workspace(blueprint: dict[str, Any], parts: dict[str, Any] | None) -> None:
	# A new custom Module Def brings its own empty workspace of the same name; adopt it.
	if frappe.db.exists("Workspace", blueprint["title"]):
		values = _workspace_values(blueprint, parts)
		values.pop("doctype")
		existing = frappe.get_doc("Workspace", blueprint["title"])
		existing.update(values)
		existing.save()
	else:
		_workspace(blueprint, parts).insert()


def _workspace(blueprint: dict[str, Any], parts: dict[str, Any] | None = None):
	return frappe.get_doc(_workspace_values(blueprint, parts))


def _workspace_values(blueprint: dict[str, Any], parts: dict[str, Any] | None) -> dict[str, Any]:
	links, shortcuts = [], []
	records, reports = [], []
	seen_labels, seen_hrefs = _home_destinations(blueprint.get("home") if parts is not None else None)
	for doctype in blueprint["doctypes"]:
		if _slug_href(doctype["name"]) in seen_hrefs:
			continue
		_add_link(links, shortcuts, records, doctype["name"], doctype["name"], "DocType")
	for report in blueprint["reports"]:
		if report["name"].strip().lower() in seen_labels:
			continue
		if _is_relative_report(report):
			query = urlencode({"report_id": report["name"]})
			shown = display_label(report["name"])
			shortcuts.append({"label": shown, "type": "URL", "url": f"/desk/huf_relative_report?{query}"})
			_add_shortcut_block(reports, shown)
		else:
			_add_link(links, shortcuts, reports, report["name"], report["name"], "Report")
	extra: dict[str, Any] = {}
	if parts is None:
		content = records + reports
	else:
		content = []
		if parts["block"]:  # counts, reports and records render inside the hero; shortcuts/links stay in the sidebar
			content.append(
				home_compiler.block("custom_block", {"custom_block_name": parts["block"], "col": 12})
			)
			extra["custom_blocks"] = [{"custom_block_name": parts["block"], "label": parts["block"]}]
	return {
		"doctype": "Workspace",
		"label": blueprint["title"],
		"title": blueprint["title"],
		"module": blueprint["title"],
		"type": "Workspace",
		"icon": "folder",
		"public": 1,
		"standard": 0,
		"roles": [{"role": blueprint["role"]}],
		"hide_custom": 0,
		"content": json.dumps(content, ensure_ascii=False, separators=(",", ":")),
		"shortcuts": shortcuts,
		"links": links,
		**extra,
	}


def _slug_href(doctype: str) -> str:
	return f"/desk/{home_compiler.slug(doctype)}"


def _home_destinations(home: dict[str, Any] | None) -> tuple[set[str], set[str]]:
	"""Labels and plain list routes the home already offers, so shortcuts never repeat them."""
	labels: set[str] = set()
	hrefs: set[str] = set()
	if not home:
		return labels, hrefs
	items = [*home.get("lists", []), *home.get("counts", []), *home.get("actions", [])]
	if home.get("primary"):
		items.append(home["primary"])
	for item in items:
		labels.add(item["label"].strip().lower())
		if item.get("open") != "new" and not item.get("filters"):
			hrefs.add(home_compiler.href(item))
	return labels, hrefs


def _plural(word: str) -> str:
	low = word.lower()
	if low.endswith(("s", "x", "z", "ch", "sh")):
		return word + "es" if not low.endswith("s") else word
	if low.endswith("y") and low[-2:-1] not in "aeiou":
		return word[:-1] + "ies"
	return word + "s"


def display_label(label: str, kind: str = "Report") -> str:
	"""Sentence-case display label; DocType shortcuts name a collection, so the last word is plural."""
	text = home_compiler.sentence(label)
	if kind == "DocType" and text:
		head, _, tail = text.rpartition(" ")
		text = f"{head} {_plural(tail)}".strip()
	return text


def _add_link(links: list, shortcuts: list, content: list, label: str, target: str, kind: str) -> None:
	label = display_label(label, kind)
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


def build_stages(blueprint: dict) -> list[dict[str, str]]:
	"""Ordered, individually idempotent stages equivalent to ``apply_blueprint``."""
	stages = [{"key": "module", "kind": "module", "name": blueprint["title"]}]
	stages += [{"key": f"doctype:{r['name']}", "kind": "doctype", "name": r["name"]} for r in blueprint["doctypes"]]
	stages += [{"key": f"report:{r['name']}", "kind": "report", "name": r["name"]} for r in blueprint["reports"]]
	home = blueprint.get("home")
	if home:
		stages.append({"key": "home:block", "kind": "home_block", "name": "block"})
	stages.append({"key": "workspace", "kind": "workspace", "name": blueprint["title"]})
	if home and home.get("landing"):
		stages.append({"key": "landing", "kind": "landing", "name": blueprint["role"]})
	return stages


def run_stage(blueprint: dict, stage: dict, done: dict[str, dict]) -> dict[str, Any]:
	"""Run one stage, skipping artifacts that already exist. ``done`` holds earlier stage results."""
	_require_builder()
	module, kind, name = blueprint["title"], stage["kind"], stage["name"]
	if kind == "module":
		if frappe.db.exists("Module Def", module):
			return {"skipped": True}
		frappe.get_doc({"doctype": "Module Def", "module_name": module, "custom": 1}).insert()
		return {"created": module}
	if kind == "doctype":
		if frappe.db.exists("DocType", name):
			return {"skipped": True}
		row = next(r for r in blueprint["doctypes"] if r["name"] == name)
		_doc_type(row, blueprint["role"], module).insert()
		frappe.clear_cache(doctype=name)
		return {"created": name}
	if kind == "report":
		row = next(r for r in blueprint["reports"] if r["name"] == name)
		relative = _is_relative_report(row)
		if frappe.db.exists("Huf Relative Report" if relative else "Report", name):
			return {"skipped": True}
		builder = persist_relative_report if relative else _report
		builder(row, blueprint["role"], module).insert()
		return {"created": name}
	if kind == "home_block":
		return {"created": insert_home_block(blueprint)}
	if kind == "workspace":
		parts = None
		if blueprint.get("home"):
			block = done.get("home:block", {}).get("created")
			parts = {"block": block}
		_save_workspace(blueprint, parts)
		return {"created": module}
	if kind == "landing":
		return {"landing": _set_landing(blueprint["role"], f"/desk/{home_compiler.slug(module)}")}
	raise ContractError(f"Unknown build stage {kind!r}")
