"""Compile typed Studio pages to the installed native component contract."""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, flatten
from huf.ai.deskai.studio_authoring.blocks._render import _HAIRLINE, _text
from huf.ai.deskai.studio_authoring.blocks.context import BlockCompileContext

# Verified in Studio's json_types/studio/{TextBlock,Repeater}.json and
# json_types/frappeui/Button.json, plus the installed runtime implementations.
_TEXT_SIZES = {"heading": "text-2xl", "intro": "text-p-base"}


def compile_plan(plan: dict) -> list[dict]:
	"""Compile every normalized page and return its native blocks and resources."""
	pages = plan["pages"]
	compiled = []
	for page in pages:
		blocks, resources, variables = _compile_page(plan, page)
		entry = {"id": page["id"], "route": page["route"], "blocks": blocks, "resources": resources}
		if variables:
			entry["variables"] = variables
		compiled.append(entry)
	return compiled


def compile_page(plan: dict, page: dict) -> tuple[list[dict], list[dict]]:
	"""Compile a page into responsive native blocks and verified data sources."""
	blocks, resources, _variables = _compile_page(plan, page)
	return blocks, resources


def _compile_page(plan: dict, page: dict) -> tuple[list[dict], list[dict], list[dict]]:
	bindings = {item["id"]: item for item in plan["bindings"]}
	actions = {item["id"]: item for item in plan["actions"]}
	layout = _with_recent_rail(page["layout"], bindings) if plan["app"].get("navigation") else page["layout"]
	has_header = bool(layout) and layout[0]["kind"] == "page_header"
	header_primary = has_header and "primary_action" in layout[0]
	navigation_style = plan["app"].get("navigation")
	children = []
	if not has_header:
		children.append(_text("page-heading", page["title"], "h1", _TEXT_SIZES["heading"]))
	if not navigation_style:
		# Plans without app.navigation keep the original link bar so their output is unchanged.
		legacy_nav = _legacy_navigation(plan, page)
		if legacy_nav and not has_header:
			children.append(legacy_nav)
	resources = []
	resource_ids = set()
	table_bindings = {b["binding"] for b in flatten(layout) if b["kind"] == "data_table"}
	title_bindings = {b["binding"] for b in flatten(layout) if b["kind"] in _TITLED_KINDS}
	titles = {bid: _link_titles(bindings[bid]) for bid in title_bindings}

	def add_list_resource(binding: dict) -> None:
		if binding["id"] not in resource_ids:
			resources.append(
				_resource(
					plan,
					page,
					binding,
					with_name=binding["id"] in table_bindings,
					extra_fields=[spec for _, spec in titles.get(binding["id"], {}).values()],
				)
			)
			resource_ids.add(binding["id"])

	def add_count_resource(binding: dict) -> str:
		name = _count_name(binding["id"], bindings)
		if name not in resource_ids:
			resources.append(_count_resource(plan, page, binding, name))
			resource_ids.add(name)
		return name

	ctx = BlockCompileContext(
		plan=plan,
		page=page,
		bindings=bindings,
		actions=actions,
		navigation_style=navigation_style,
		has_header=has_header,
		header_primary=header_primary,
		titles=titles,
		resources=resources,
		add_list_resource=add_list_resource,
		add_count_resource=add_count_resource,
		legacy_navigation=lambda: _legacy_navigation(plan, page),
	)
	rail_indexes = _rail_indexes(layout) if navigation_style else set()
	ctx.rail = bool(rail_indexes)
	main_children, rail_children = [], []
	for index, block in enumerate(layout, start=1):
		ctx.index = index
		compiled = REGISTRY[block["kind"]].compile(block, ctx)
		if index in rail_indexes:
			rail_children.extend(compiled)
		elif rail_indexes and block["kind"] != "page_header":
			main_children.extend(compiled)
		else:
			children.extend(compiled)
	if rail_indexes:
		children.append(_two_column(main_children, rail_children))
	if navigation_style:
		_body_text_14(children)
		resources.append(_access_resource(plan, page))
		return [_shell_root(plan, page, children, navigation_style)], resources, ctx.variables
	return [_root(page, children)], resources, ctx.variables


def _body_text_14(nodes: list[dict]) -> None:
	"""Navigation plans: body text (cells, row titles, detail values) is 14px; meta/labels keep their 13px floor."""
	for node in nodes:
		if node.get("componentName") == "TextBlock" and node.get("componentProps", {}).get("fontSize") == "text-base":
			node.setdefault("baseStyles", {}).setdefault("fontSize", "14px")
		_body_text_14(node.get("children") or [])


def _with_recent_rail(layout: list[dict], bindings: dict) -> list[dict]:
	"""Append a compact "Recently updated" list (same binding, modified desc, 5 rows) for a work_queue without a secondary list.

	The page's blocks keep their positions; the added table is the last block, so ids and the phone order of
	the existing blocks do not change. Skipped when the page would not use the desktop rail.
	"""
	marked = next((b for b in layout if b["kind"] == "data_table" and b.get("recent_rail")), None)
	if marked is None:
		return layout
	source = bindings[marked["binding"]]
	rid = f"{source['id']}_recent"
	derived = {**source, "id": rid, "sort": {"field": "modified", "order": "DESC"}, "limit": 5}
	extra = {"kind": "data_table", "binding": rid, "title": "Recently updated", "columns": marked["columns"][:2]}
	candidate = [*layout, extra]
	if not _rail_indexes(candidate):
		return layout
	bindings[rid] = derived
	return candidate


_RAIL_KINDS = {"page_header", "stat_cards", "data_table", "chart"}


def _rail_indexes(layout: list[dict]) -> set[int]:
	"""1-based layout positions that move to the right rail on wide screens (stat cards, extra tables).

	Only simple summary pages qualify: header, stat strip, chart and tables, with a main table or chart to fill the left column.
	"""
	kinds = [block["kind"] for block in layout]
	if not set(kinds) <= _RAIL_KINDS or not ({"data_table", "chart"} & set(kinds)):
		return set()
	tables = [i for i, kind in enumerate(kinds, start=1) if kind == "data_table"]
	rail = {i for i, kind in enumerate(kinds, start=1) if kind == "stat_cards"}
	# The first table (or the chart) is the main column; further tables sit in the rail.
	rail |= set(tables[1:])
	return rail if rail else set()


def _two_column(main: list[dict], rail: list[dict]) -> dict:
	"""2/3 main column and 1/3 rail; wraps to one column (rail first) when the content area is narrow."""
	for item in rail:
		# Phone: the rail dissolves into the column so stats lead and extra lists trail the main content.
		first = item["componentId"].startswith("stats-")
		item["tabletStyles"] = {**item.get("tabletStyles", {}), "order": "1" if first else "3", "flex": "1 1 100%", "width": "100%"}
	return {
		"componentId": "content-columns",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "row", "flexWrap": "wrap", "gap": "24px", "alignItems": "flex-start", "width": "100%"},
		"children": [
			{
				"componentId": "content-main",
				"componentName": "div",
				"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "24px", "flex": "2 1 560px", "minWidth": "0px", "minHeight": "0px"},
				"tabletStyles": {"flex": "1 1 100%", "order": "2", "width": "100%"},
				"children": main,
			},
			{
				"componentId": "content-rail",
				"componentName": "div",
				"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "24px", "flex": "1 1 280px", "minWidth": "0px", "minHeight": "0px", "position": "sticky", "top": "16px", "alignSelf": "flex-start"},
				"tabletStyles": {"display": "contents"},
				"children": rail,
			},
		],
	}


def _legacy_navigation(plan: dict, page: dict) -> dict | None:
	navigation = [item for item in plan["pages"] if item["route"] != page["route"]]
	if not navigation:
		return None
	return {
		"componentId": "page-navigation",
		"componentName": "div",
		"originalElement": "nav",
		"baseStyles": {"display": "flex", "flexWrap": "wrap", "gap": "8px"},
		"mobileStyles": {"gap": "6px"},
		"children": [
			{
				"componentId": f"navigate-{target['id']}",
				"componentName": "Button",
				"componentProps": {
					"label": target["title"],
					"route": target["route"],
					"variant": "outline",
					"size": "sm",
				},
			}
			for target in navigation
		],
	}


def _root(page: dict, children: list[dict]) -> dict:
	return {
		"componentId": "root",
		"componentName": "div",
		"blockName": "body",
		"originalElement": "body",
		"baseStyles": {
			"minHeight": "100%",
			"width": "inherit",
			"backgroundColor": "var(--surface-base)",
		},
		"children": [
			{
				"componentId": "content",
				"componentName": "div",
				"originalElement": "main",
				"baseStyles": {
					"display": "flex",
					"flexDirection": "column",
					"gap": "24px",
					"maxWidth": "940px",
					"margin": "0 auto",
					"padding": "40px 20px",
					"color": "var(--ink-gray-8)",
				},
				"mobileStyles": {"padding": "24px 12px", "gap": "20px"},
				"children": children,
			}
		],
	}


def _resource(plan: dict, page: dict, binding: dict, *, with_name: bool = False, extra_fields: list | None = None) -> dict:
	identity = ":".join((plan["app"]["slug"], page["id"], binding["id"]))
	resource_id = f"deskai-{hashlib.sha256(identity.encode()).hexdigest()}"
	return {
		"name": resource_id,
		"resource_type": "Document List",
		"resource_name": binding["id"],
		"document_type": binding["doctype"],
		# Data tables key rows by name and row actions need it; it is never a plan field.
		"fields": [*binding["fields"], *(["name"] if with_name and "name" not in binding["fields"] else []), *(extra_fields or [])],
		"filters": {field: [operator, value] for field, operator, value in binding["filters"]},
		"limit": binding["limit"],
		"sort_field": binding["sort"]["field"],
		"sort_order": binding["sort"]["order"],
		"auto": 1,
	}


# ---- Typed app shell and DESIGN.md page archetypes (page_header, stat_cards, data_table) ----
# Studio runs on the Studio runtime breakpoints: tabletStyles apply below 768px and
# mobileStyles below 576px (cascading), so the shell collapses at the 768px boundary.

_COUNT_URL = "/api/method/frappe.client.get_count"


def _count_name(binding_id: str, bindings: dict) -> str:
	name = f"{binding_id}_count"
	if name in bindings:
		raise ContractError("A data source ID collides with a generated stat count")
	return name


def _count_resource(plan: dict, page: dict, binding: dict, name: str) -> dict:
	"""Server-side row count through Studio's native API Resource (permission-filtered)."""
	identity = ":".join((plan["app"]["slug"], page["id"], name))
	return {
		"name": f"deskai-{hashlib.sha256(identity.encode()).hexdigest()}",
		"resource_type": "API Resource",
		"resource_name": name,
		"url": _COUNT_URL,
		"method": "POST",
		"params": {
			"doctype": binding["doctype"],
			"filters": {field: [operator, value] for field, operator, value in binding["filters"]},
		},
		"auto": 1,
	}


_ACCESS_URL = "/api/method/huf.ai.deskai.studio_authoring.access.app_access"
_ACCESS = "app_access"
_ACCESS_DENIED = f"{{{{ !{_ACCESS}.loading && !!{_ACCESS}.data && {_ACCESS}.data.can_read === false }}}}"
_ACCESS_OK = f"{{{{ !{_ACCESS}.loading && !({_ACCESS}.data && {_ACCESS}.data.can_read === false) }}}}"


def _access_resource(plan: dict, page: dict) -> dict:
	"""Server-side read check of the DocTypes the approved plan binds (stored at confirm, never client supplied)."""
	identity = ":".join((plan["app"]["slug"], page["id"], _ACCESS))
	return {
		"name": f"deskai-{hashlib.sha256(identity.encode()).hexdigest()}",
		"resource_type": "API Resource",
		"resource_name": _ACCESS,
		"url": _ACCESS_URL,
		"method": "GET",
		"params": {"app": plan["app"]["slug"]},
		"auto": 1,
	}


def _access_panel(plan: dict) -> dict:
	"""Centered no-access message, shown only when the check says the viewer cannot read the app's data."""
	title = plan["app"]["title"]
	role = f"({_ACCESS}.data && {_ACCESS}.data.missing_role_hint)"
	guest = f"({_ACCESS}.data && {_ACCESS}.data.guest)"
	ask = f"{{{{ {guest} ? 'Log in with an account that has access.' : ({role} ? 'Ask an administrator for the ' + {role} + ' role.' : 'Ask an administrator for access.') }}}}"
	return {
		"componentId": "access-panel",
		"componentName": "div",
		"visibilityCondition": _ACCESS_DENIED,
		"baseStyles": {
			"display": "flex", "flexDirection": "column", "alignItems": "center", "justifyContent": "center",
			"gap": "12px", "minHeight": "100vh", "padding": "24px 16px", "textAlign": "center", "color": "var(--ink-gray-8)",
		},
		"children": [
			_text("access-title", f"You don't have access to {title}.", "h1", "text-xl", {"fontWeight": "600"}),
			_text("access-hint", ask, "p", "text-p-base", {"color": "var(--ink-gray-6)", "maxWidth": "420px"}),
			{
				"componentId": "access-home",
				"componentName": "Button",
				"componentProps": {"label": "Go to desk home", "href": "/app", "variant": "subtle", "size": "md"},
				"visibilityCondition": f"{{{{ !{guest} }}}}",
			},
			{
				"componentId": "access-login",
				"componentName": "Button",
				"componentProps": {"label": "Log in", "href": "/login", "variant": "subtle", "size": "md"},
				"visibilityCondition": f"{{{{ !!{guest} }}}}",
			},
		],
	}


def _shell_root(plan: dict, page: dict, children: list[dict], style: str) -> dict:
	"""App shell: left rail (sidebar) or top bar (header); the rail collapses to tabs below 768px."""
	items = [
		{
			"componentId": f"shell-link-{item['id']}",
			"componentName": "Button",
			"componentProps": {
				"label": item["title"],
				"route": item["route"],
				"variant": "subtle" if item["route"] == page["route"] else "ghost",
				"size": "md",
			},
			"baseStyles": {"width": "100%", "justifyContent": "flex-start"} if style == "sidebar" else {"flex": "none"},
			"tabletStyles": {"width": "auto", "flex": "none", "minHeight": "40px"},
		}
		for item in plan["pages"]
	]
	title = _text(
		"shell-title",
		plan["app"]["title"],
		"p",
		"text-base",
		{"fontWeight": "600", "color": "var(--ink-gray-8)", "padding": "4px 8px 12px"}
		if style == "sidebar"
		else {"fontWeight": "600", "color": "var(--ink-gray-8)", "padding": "0px 12px 0px 0px", "flex": "none"},
	)
	title["tabletStyles"] = {"display": "none"}
	if style == "sidebar":
		nav_styles = {
			"display": "flex",
			"flexDirection": "column",
			"gap": "2px",
			"width": "232px",
			"flex": "none",
			"padding": "20px 12px",
			"borderWidth": "0px 1px 0px 0px",
			"borderColor": "var(--outline-gray-1)",
			"borderStyle": "solid",
		}
		nav_tablet = {
			"flexDirection": "row",
			"alignItems": "center",
			"width": "100%",
			"overflowX": "auto",
			"padding": "8px 12px",
			"gap": "4px",
			"borderWidth": "0px 0px 1px 0px",
		}
		shell_styles = {"display": "flex", "flexDirection": "row", "minHeight": "100vh"}
	else:
		nav_styles = {
			"display": "flex",
			"flexDirection": "row",
			"alignItems": "center",
			"gap": "4px",
			"width": "100%",
			"overflowX": "auto",
			"padding": "8px 28px",
			**_HAIRLINE,
		}
		nav_tablet = {"padding": "8px 12px"}
		shell_styles = {"display": "flex", "flexDirection": "column", "minHeight": "100vh"}
	nav = {
		"componentId": "shell-navigation",
		"componentName": "div",
		"originalElement": "nav",
		"baseStyles": nav_styles,
		"tabletStyles": nav_tablet,
		"children": [title, *items],
	}
	content = {
		"componentId": "content",
		"componentName": "div",
		"originalElement": "main",
		"baseStyles": {"flex": "1", "minWidth": "0px", "color": "var(--ink-gray-8)"},
		"children": [
			{
				"componentId": "content-inner",
				"componentName": "div",
				"baseStyles": {
					"display": "flex",
					"flexDirection": "column",
					"gap": "24px",
					"maxWidth": "1240px",
					"margin": "0 auto",
					"padding": "24px 28px 48px",
				},
				"tabletStyles": {"padding": "20px 16px 40px"},
				"mobileStyles": {"padding": "16px 12px 40px", "gap": "20px"},
				"children": children,
			}
		],
	}
	return {
		"componentId": "root",
		"componentName": "div",
		"blockName": "body",
		"originalElement": "body",
		"baseStyles": {"minHeight": "100%", "width": "inherit", "backgroundColor": "var(--surface-base)"},
		"children": [
			{
				"componentId": "shell",
				"componentName": "div",
				"baseStyles": shell_styles,
				"tabletStyles": {"flexDirection": "column"},
				"visibilityCondition": _ACCESS_OK,
				"children": [nav, content],
			},
			_access_panel(plan),
		],
	}


_TITLED_KINDS = frozenset({"data_table", "schedule", "board", "record_list"})


def _link_titles(binding: dict) -> dict[str, tuple[str, str]]:
	"""Map Link fields to (display alias, select spec) so tables show titles, not record IDs.

	Uses Frappe's `link_field.target_field as alias` select. A title is joined only when the
	compiling user can read the target DocType and title field. Viewers at runtime may lack that
	read: Frappe's db_query strips joined columns the viewer cannot read (db_query.py:766-787),
	so the alias is then absent and cells fall back to the stored ID (`alias || field`).
	"""
	result: dict[str, tuple[str, str]] = {}
	try:
		import frappe
		from frappe.model import get_permitted_fields

		meta = frappe.get_meta(binding["doctype"])
		for field in binding["fields"]:
			df = meta.get_field(field)
			target = getattr(df, "options", None) if df is not None and df.fieldtype == "Link" else None
			if not target or not frappe.has_permission(target, "read"):
				continue
			target_meta = frappe.get_meta(target)
			readable = set(get_permitted_fields(target))
			candidates = [
				target_meta.get("title_field"),
				*[f.strip() for f in (target_meta.get("search_fields") or "").split(",")],
				"title",
				"full_name",
			]
			title = next((f for f in candidates if f and f != "name" and target_meta.has_field(f) and f in readable), None)
			alias = f"{field}_{title}" if title else ""
			if title and alias not in binding["fields"]:
				result[field] = (alias, f"{field}.{title} as {alias}")
	except Exception:  # noqa: BLE001 - no site/meta available: fall back to plain IDs
		return {}
	return result

