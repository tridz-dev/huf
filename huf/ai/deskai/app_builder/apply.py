"""Create validated custom DocTypes, Report Builder records and a workspace."""

# ruff: noqa: BLE001, TRY003

from __future__ import annotations

import json
import re
import uuid
from typing import Any
from urllib.parse import urlencode

import frappe

from huf.ai.deskai.app_builder import home as home_compiler
from huf.ai.deskai.app_builder import icons
from huf.ai.deskai.app_builder.shell_icons import apply_shell_icons
from huf.ai.deskai.app_builder.home_parts import (
	_fill_home_depth,
	_hero_links,
	_home_destinations,
	_is_relative_report,
	_list_config,
	_slug_href,
	_title_field,
	display_label,
)
from huf.ai.deskai.app_builder.relative_reports import persist_relative_report
from huf.ai.deskai.app_builder.validation import series_prefix, validate_blueprint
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
		picked = icons.blueprint_icons(blueprint)["doctypes"]
		for row in blueprint["doctypes"]:
			current = f"DocType {row['name']}"
			_doc_type(row, blueprint["role"], module, {d["name"]: d for d in blueprint["doctypes"]}, _prefixes(blueprint), picked[row["name"]]).insert()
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


def _prefixes(blueprint: dict[str, Any]) -> dict[str, str]:
	"""Unique naming-series prefix per blueprint DocType, in blueprint order (same rule as validation)."""
	out: dict[str, str] = {}
	for row in blueprint["doctypes"]:
		out[row["name"]] = series_prefix(row["name"], set(out.values()))
	return out


def _doc_type(row: dict[str, Any], role: str, module: str, doctypes: dict[str, Any] | None = None, prefixes: dict[str, str] | None = None, icon: str | None = None):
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
	prefix = (prefixes or {}).get(row["name"]) or series_prefix(row["name"])
	return frappe.get_doc(
		{
			"doctype": "DocType",
			"name": row["name"],
			"custom": 1,
			"icon": icon or icons.doctype_icon(row),
			"module": module,
			"engine": "InnoDB",
			"autoname": f"{prefix}-.####",
			"title_field": title_field,
			"show_title_field_in_link": int(bool(title_field)),
			"sort_field": "modified",
			"sort_order": "DESC",
			"track_changes": 1,
			"fields": fields,
			"permissions": [{"role": role, "read": 1, "write": 1, "create": 1, "delete": 0, "report": 1}],
		}
	)


def _report(row: dict[str, Any], role: str, module: str):
	settings = {
		# Report View always puts name and docstatus first and saves them with the rest.
		"fields": [[field, row["doctype"]] for field in ("name", "docstatus", *row["columns"])],
		# The native filter widget matches "Timespan" case-sensitively.
		"filters": [
			[row["doctype"], field, "Timespan" if operator == "timespan" else operator, value]
			for field, operator, value in row["filters"]
		],
		# Report View compares these keys with its own state on load and shows "Not Saved"
		# on any difference, so every key it reads is spelled the way it would save it.
		"order_by": f"`tab{row['doctype']}`.`creation` desc",
		"add_totals_row": 0,
		"page_length": 100,
		"column_widths": {},
		"group_by": None,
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
	apply_shell_icons(blueprint)


def _workspace(blueprint: dict[str, Any], parts: dict[str, Any] | None = None):
	return frappe.get_doc(_workspace_values(blueprint, parts))


def _workspace_values(blueprint: dict[str, Any], parts: dict[str, Any] | None) -> dict[str, Any]:
	links, shortcuts = [], []
	records, reports = [], []
	seen_labels, seen_hrefs = _home_destinations(blueprint.get("home") if parts is not None else None)
	picked = icons.blueprint_icons(blueprint)
	for doctype in blueprint["doctypes"]:
		if _slug_href(doctype["name"]) in seen_hrefs:
			continue
		_add_link(links, shortcuts, records, doctype["name"], doctype["name"], "DocType", picked["doctypes"][doctype["name"]])
	for report in blueprint["reports"]:
		if report["name"].strip().lower() in seen_labels:
			continue
		if _is_relative_report(report):
			query = urlencode({"report_id": report["name"]})
			shown = display_label(report["name"])
			shortcuts.append({"label": shown, "type": "URL", "url": f"/desk/huf_relative_report?{query}", "icon": picked["reports"][report["name"]]})
			_add_shortcut_block(reports, shown)
		else:
			_add_link(links, shortcuts, reports, report["name"], report["name"], "Report", picked["reports"][report["name"]])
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
		"icon": picked["header"],
		"indicator_color": icons.COLOR,
		"public": 1,
		"standard": 0,
		"roles": [{"role": blueprint["role"]}],
		"hide_custom": 0,
		"content": json.dumps(content, ensure_ascii=False, separators=(",", ":")),
		"shortcuts": shortcuts,
		"links": links,
		**extra,
	}


def _add_link(links: list, shortcuts: list, content: list, label: str, target: str, kind: str, icon: str = "") -> None:
	label = display_label(label, kind)
	links.append(
		{
			"label": label,
			"link_to": target,
			"link_type": kind,
			"type": "Link",
			"hidden": 0,
			"is_query_report": 0,
			"icon": icon,
		}
	)
	shortcuts.append(
		{"label": label, "link_to": target, "type": kind, "doc_view": "List" if kind == "DocType" else "", "icon": icon}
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
		_doc_type(row, blueprint["role"], module, prefixes=_prefixes(blueprint), icon=icons.blueprint_icons(blueprint)["doctypes"][name]).insert()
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
