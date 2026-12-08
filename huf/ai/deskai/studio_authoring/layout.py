"""Compile typed Studio pages to the installed native component contract."""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.component_packaging import COMPONENT_ID

# Verified in Studio's json_types/studio/{TextBlock,Repeater}.json and
# json_types/frappeui/Button.json, plus the installed runtime implementations.
_TEXT_SIZES = {"heading": "text-2xl", "intro": "text-p-base"}


def compile_plan(plan: dict) -> list[dict]:
	"""Compile every normalized page and return its native blocks and resources."""
	pages = plan["pages"]
	compiled = []
	for page in pages:
		blocks, resources = compile_page(plan, page)
		compiled.append({"id": page["id"], "route": page["route"], "blocks": blocks, "resources": resources})
	return compiled


def compile_page(plan: dict, page: dict) -> tuple[list[dict], list[dict]]:
	"""Compile a page into responsive native blocks and verified data sources."""
	bindings = {item["id"]: item for item in plan["bindings"]}
	actions = {item["id"]: item for item in plan["actions"]}
	layout = page["layout"]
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
	table_bindings = {b["binding"] for b in layout if b["kind"] == "data_table"}
	titles = {bid: _link_titles(bindings[bid]) for bid in table_bindings}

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

	for index, block in enumerate(layout, start=1):
		kind = block["kind"]
		if kind == "heading":
			children.append(_text(f"heading-{index}", block["text"], "h2", "text-xl"))
		elif kind == "record_list":
			binding = bindings[block["binding"]]
			add_list_resource(binding)
			children.append(_record_list(binding, index))
		elif kind == "action_button":
			action = actions.get(block["action"])
			if action is None:
				raise ContractError("Studio action does not resolve to a fixed lending control")
			children.append(_lending_controls(block["action"], action, index))
		elif kind == "page_header":
			children.append(_page_header(block, actions))
			if not navigation_style:
				legacy_nav = _legacy_navigation(plan, page)
				if legacy_nav:
					children.append(legacy_nav)
		elif kind == "stat_cards":
			names = [add_count_resource(bindings[card["binding"]]) for card in block["cards"]]
			children.append(_stat_cards(block, names, index))
		elif kind == "data_table":
			binding = bindings[block["binding"]]
			add_list_resource(binding)
			children.append(_data_table(block, binding, actions, index, header_primary, titles[binding["id"]]))
	if navigation_style:
		return [_shell_root(plan, page, children, navigation_style)], resources
	return [_root(page, children)], resources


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


def _record_list(binding: dict, index: int) -> dict:
	data_key = "name" if "name" in binding["fields"] else binding["fields"][0]
	return {
		"componentId": f"records-{index}",
		"componentName": "Repeater",
		"componentProps": {
			"data": f"{{{{ {binding['id']}.data }}}}",
			"dataKey": data_key,
			"emptyStateMessage": f"No {binding['doctype'].lower()} records to show yet.",
		},
		"baseStyles": {"width": "100%"},
		"mobileStyles": {"width": "100%"},
		"children": [
			{
				"componentId": f"record-card-{index}",
				"componentName": "div",
				"baseStyles": {
					"display": "flex",
					"flexDirection": "column",
					"gap": "8px",
					"padding": "16px",
					"border": "1px solid var(--outline-gray-2)",
					"borderRadius": "8px",
				},
				"mobileStyles": {"width": "100%", "padding": "12px"},
				"children": [
					_text(
						f"record-{index}-{field_index}",
						f"{{{{ dataItem.{field} }}}}",
						"p",
						"text-p-base",
					)
					for field_index, field in enumerate(binding["fields"], start=1)
				],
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


def _lending_controls(action_id: str, action: dict, index: int) -> dict:
	if action_id not in {"issue_book", "return_book"} or action.get("id") != action_id:
		raise ContractError("Studio action does not resolve to a fixed lending control")
	return {
		"componentId": f"lending-controls-{index}",
		"componentName": COMPONENT_ID,
		"isStudioComponent": True,
		"componentProps": {"actions": [action_id]},
		"baseStyles": {"width": "100%"},
	}


def _text(block_id: str, text: str, tag: str, size: str, styles: dict | None = None) -> dict:
	block = {
		"componentId": block_id,
		"componentName": "TextBlock",
		"componentProps": {"text": text, "tag": tag, "fontSize": size},
	}
	if styles:
		block["baseStyles"] = styles
	return block


# ---- Typed app shell and DESIGN.md page archetypes (page_header, stat_cards, data_table) ----
# Studio runs on the Studio runtime breakpoints: tabletStyles apply below 768px and
# mobileStyles below 576px (cascading), so the shell collapses at the 768px boundary.

_HAIRLINE = {"borderWidth": "0px 0px 1px 0px", "borderColor": "var(--outline-gray-1)", "borderStyle": "solid"}
_MONTHS = "['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']"
_TONE_INK = {
	"gray": "var(--ink-gray-9)",
	"blue": "var(--ink-blue-5)",
	"green": "var(--ink-green-5)",
	"orange": "var(--ink-amber-5)",
	"red": "var(--ink-red-5)",
}
_ACTION_LABELS = {"issue_book": "Issue a book", "return_book": "Return a book"}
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
			"tabletStyles": {"width": "auto", "flex": "none"},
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
					"maxWidth": "1120px",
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
				"children": [nav, content],
			}
		],
	}


def _trigger(action_id: str, block_id: str, variant: str) -> dict:
	"""The packaged lending component in button mode: opens its typed form in a panel."""
	if action_id not in _ACTION_LABELS:
		raise ContractError("Studio action does not resolve to a fixed lending control")
	return {
		"componentId": block_id,
		"componentName": COMPONENT_ID,
		"isStudioComponent": True,
		"componentProps": {"actions": [action_id], "trigger": _ACTION_LABELS[action_id], "variant": variant},
	}


def _page_header(block: dict, actions: dict) -> dict:
	title_column = {
		"componentId": "page-header-text",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "4px", "minWidth": "0px"},
		"children": [
			_text("page-header-title", block["title"], "h1", "text-2xl", {"fontWeight": "600", "color": "var(--ink-gray-9)"}),
			*(
				[_text("page-header-subtitle", block["subtitle"], "p", "text-p-base", {"color": "var(--ink-gray-6)"})]
				if "subtitle" in block
				else []
			),
		],
	}
	children = [title_column]
	primary = block.get("primary_action")
	if primary and "action" in primary:
		if primary["action"] not in actions:
			raise ContractError("Studio action does not resolve to a fixed lending control")
		children.append(_trigger(primary["action"], "page-header-primary", "solid"))
	elif primary:
		children.append(
			{
				"componentId": "page-header-primary",
				"componentName": "Button",
				"componentProps": {"label": primary["label"], "route": primary["route"], "variant": "solid"},
			}
		)
	return {
		"componentId": "page-header",
		"componentName": "div",
		"originalElement": "header",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "row",
			"alignItems": "center",
			"justifyContent": "space-between",
			"flexWrap": "wrap",
			"gap": "16px",
			"minHeight": "48px",
		},
		"mobileStyles": {"gap": "12px"},
		"children": children,
	}


def _stat_cards(block: dict, resource_names: list[str], index: int) -> dict:
	cells = []
	for position, (card, name) in enumerate(zip(block["cards"], resource_names, strict=True), start=1):
		first = position == 1
		cells.append(
			{
				"componentId": f"stat-{index}-{position}",
				"componentName": "div",
				"baseStyles": {
					"display": "flex",
					"flexDirection": "column",
					"gap": "4px",
					"flex": "1 1 0px",
					"minWidth": "120px",
					"padding": "0px 24px 0px 0px" if first else "0px 24px",
					"borderWidth": "0px" if first else "0px 0px 0px 1px",
					"borderColor": "var(--outline-gray-1)",
					"borderStyle": "solid",
				},
				"mobileStyles": {"flex": "1 1 40%", "padding": "0px 12px 0px 0px", "borderWidth": "0px"},
				"children": [
					_text(f"stat-{index}-{position}-label", card["label"], "p", "text-sm", {"color": "var(--ink-gray-5)"}),
					_text(
						f"stat-{index}-{position}-value",
						f"{{{{ String({name}.data ?? '-') }}}}",
						"p",
						"text-3xl",
						{"fontWeight": "600", "color": _TONE_INK[card["tone"]]},
					),
				],
			}
		)
	return {
		"componentId": f"stats-{index}",
		"componentName": "div",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "row",
			"flexWrap": "wrap",
			"gap": "16px 0px",
			"padding": "16px 0px",
			"borderWidth": "1px 0px 1px 0px",
			"borderColor": "var(--outline-gray-1)",
			"borderStyle": "solid",
		},
		"children": cells,
	}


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


def _value(field: str, titles: dict) -> str:
	# Frappe drops joined columns the viewer cannot read, so fall back to the stored ID.
	if field in titles:
		return f"(dataItem.{titles[field][0]} || dataItem.{field})"
	return f"dataItem.{field}"


def _date_value(field: str) -> str:
	item = f"dataItem.{field}"
	return f"({item} ? (+{item}.slice(8, 10)) + ' ' + {_MONTHS}[+{item}.slice(5, 7) - 1] + ' ' + {item}.slice(0, 4) : '')"


def _date_expression(field: str) -> str:
	return f"{{{{ {_date_value(field)} }}}}"


def _badge_theme_expression(field: str) -> str:
	item = f"dataItem.{field}"
	return (
		f"{{{{ {item} === 'Overdue' ? 'red' : ({item} === 'Returned' ? 'green' : "
		f"({item} === 'On Loan' || {item} === 'Issued' ? 'blue' : 'gray')) }}}}"
	)


def _grid_columns(columns: list[dict], row_action: bool) -> str:
	tracks = ["minmax(0, 2fr)" if i == 0 else "minmax(0, 1fr)" for i in range(len(columns))]
	if row_action:
		tracks.append("96px")
	return " ".join(tracks)


def _cell(column: dict, index: int, position: int, titles: dict) -> dict:
	field, kind = column["field"], column["kind"]
	cell_id = f"cell-{index}-{position}"
	lead = position == 1
	color = "var(--ink-gray-8)" if lead else "var(--ink-gray-7)"
	value = _value(field, titles)
	if kind == "date":
		inner = _text(f"{cell_id}-text", _date_expression(field), "p", "text-base", {"color": color})
	elif kind == "badge":
		inner = {
			"componentId": f"{cell_id}-badge",
			"componentName": "Badge",
			"componentProps": {
				"label": f"{{{{ dataItem.{field} }}}}",
				"theme": _badge_theme_expression(field),
				"variant": "subtle",
				"size": "md",
			},
		}
	elif kind == "link":
		inner = {
			"componentId": f"{cell_id}-link",
			"componentName": "Button",
			"componentProps": {"label": f"{{{{ {value} }}}}", "route": column["route"], "variant": "ghost"},
		}
	else:
		inner = _text(f"{cell_id}-text", f"{{{{ {value} }}}}", "p", "text-base", {"color": color})
	cell = {
		"componentId": cell_id,
		"componentName": "div",
		"baseStyles": {"minWidth": "0px", "overflow": "hidden"},
		"children": [inner],
	}
	# Phone list item: first column is the title line, badges sit right of it, and the other
	# text columns are folded into the meta line, so their own cells hide.
	if lead:
		cell["tabletStyles"] = {"gridColumn": "1", "gridRow": "1"}
	elif kind == "badge":
		cell["tabletStyles"] = {"gridColumn": "2", "gridRow": "1", "justifySelf": "end"}
	else:
		cell["tabletStyles"] = {"display": "none"}
	return cell


def _meta_line(columns: list[dict], index: int, titles: dict) -> dict | None:
	parts = []
	for column in columns[1:]:
		if column["kind"] == "badge":
			continue
		parts.append(_date_value(column["field"]) if column["kind"] == "date" else _value(column["field"], titles))
	if not parts:
		return None
	line = _text(
		f"meta-{index}",
		f"{{{{ [{', '.join(parts)}].filter(Boolean).join(' \u00b7 ') }}}}",
		"p",
		"text-sm",
		{"color": "var(--ink-gray-5)", "display": "none", "gridColumn": "1", "gridRow": "2"},
	)
	line["tabletStyles"] = {"display": "block", "gridColumn": "1", "gridRow": "2"}
	return line


def _empty_state(block: dict, binding: dict, actions: dict, index: int, header_primary: bool) -> dict:
	empty = block.get("empty") or {"title": f"No {binding['doctype'].lower()} records yet"}
	children = [
		{
			"componentId": f"empty-{index}-icon",
			"componentName": "div",
			"baseStyles": {
				"display": "flex",
				"padding": "12px",
				"borderRadius": "9999px",
				"backgroundColor": "var(--surface-gray-2)",
				"color": "var(--ink-gray-5)",
			},
			"children": [
				{
					"componentId": f"empty-{index}-icon-glyph",
					"componentName": "Icon",
					"componentProps": {"icon": "lucide-inbox"},
				}
			],
		},
		_text(f"empty-{index}-title", empty["title"], "p", "text-base", {"color": "var(--ink-gray-7)"}),
	]
	if "caption" in empty:
		children.append(_text(f"empty-{index}-caption", empty["caption"], "p", "text-sm", {"color": "var(--ink-gray-5)"}))
	if "cta" in empty:
		if empty["cta"] not in actions:
			raise ContractError("Studio action does not resolve to a fixed lending control")
		# The header already carries the page's one solid primary; the CTA then steps down.
		children.append(_trigger(empty["cta"], f"empty-{index}-cta", "subtle" if header_primary else "solid"))
	name = binding["id"]
	return {
		"componentId": f"empty-{index}",
		"componentName": "div",
		"visibilityCondition": f"{{{{ !{name}.loading && ({name}.data || []).length === 0 }}}}",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "column",
			"alignItems": "center",
			"textAlign": "center",
			"gap": "12px",
			"padding": "64px 0px",
		},
		"mobileStyles": {"padding": "40px 0px"},
		"children": children,
	}


def _data_table(block: dict, binding: dict, actions: dict, index: int, header_primary: bool, titles: dict) -> dict:
	columns = block["columns"]
	name = binding["id"]
	row_action = block.get("row_action")
	template = _grid_columns(columns, bool(row_action))
	grid = {"display": "grid", "gridTemplateColumns": template, "columnGap": "16px", "alignItems": "center", "width": "100%"}
	head_cells = [
		{
			"componentId": f"head-{index}-{position}",
			"componentName": "div",
			"baseStyles": {"minWidth": "0px"},
			"children": [_text(f"head-{index}-{position}-text", col["label"], "p", "text-sm", {"color": "var(--ink-gray-5)"})],
		}
		for position, col in enumerate(columns, start=1)
	]
	row_cells = [_cell(col, index, position, titles) for position, col in enumerate(columns, start=1)]
	meta = _meta_line(columns, index, titles)
	if meta:
		row_cells.append(meta)
	if row_action:
		if row_action not in actions:
			raise ContractError("Studio action does not resolve to a fixed lending control")
		action_cell = {
			"componentId": f"row-action-{index}",
			"componentName": "div",
			"baseStyles": {"display": "flex", "justifyContent": "flex-end"},
			"tabletStyles": {"gridColumn": "2", "gridRow": "2", "justifySelf": "end"},
			"children": [
				{
					"componentId": f"row-action-{index}-controls",
					"componentName": COMPONENT_ID,
					"isStudioComponent": True,
					"componentProps": {"actions": [row_action], "loan": "{{ dataItem.name }}"},
				}
			],
		}
		if "status" in binding["fields"]:
			action_cell["visibilityCondition"] = "{{ dataItem.status !== 'Returned' }}"
		row_cells.append(action_cell)
	row = {
		"componentId": f"row-{index}",
		"componentName": "div",
		"baseStyles": {"minHeight": "48px", "padding": "8px 0px", **grid, **_HAIRLINE},
		"tabletStyles": {
			"gridTemplateColumns": "minmax(0, 1fr) auto",
			"columnGap": "12px",
			"rowGap": "4px",
			"padding": "12px 0px",
			"minHeight": "60px",
		},
		"children": row_cells,
	}
	table = {
		"componentId": f"table-{index}",
		"componentName": "div",
		"visibilityCondition": f"{{{{ ({name}.data || []).length > 0 }}}}",
		"baseStyles": {"display": "flex", "flexDirection": "column", "width": "100%"},
		"children": [
			{
				"componentId": f"table-head-{index}",
				"componentName": "div",
				"baseStyles": {"padding": "0px 0px 8px 0px", **grid, **_HAIRLINE},
				"tabletStyles": {"display": "none"},
				"children": head_cells,
			},
			{
				"componentId": f"rows-{index}",
				"componentName": "Repeater",
				"componentProps": {"data": f"{{{{ {name}.data }}}}", "dataKey": "name"},
				# Studio's Repeater root is a wrapping flex row; force a single full-width column.
				"baseStyles": {"display": "flex", "flexDirection": "column", "flexWrap": "nowrap", "gap": "0px", "width": "100%"},
				"children": [row],
			},
		],
	}
	section = []
	if "title" in block:
		section.append(_text(f"table-{index}-title", block["title"], "h2", "text-lg", {"fontWeight": "600", "color": "var(--ink-gray-8)"}))
	section += [table, _empty_state(block, binding, actions, index, header_primary)]
	return {
		"componentId": f"data-table-{index}",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "12px", "width": "100%"},
		"children": section,
	}
