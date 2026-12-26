"""Data table archetype: grid rows on desktop, list items on phone."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks import empty_state
from huf.ai.deskai.studio_authoring.blocks.empty_state import SPEC as EMPTY
from huf.ai.deskai.studio_authoring.blocks._render import _HAIRLINE, _text
from huf.ai.deskai.studio_authoring.blocks._routes import check_opens
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _list, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain
from huf.ai.deskai.studio_authoring.blocks.data import _rows
from huf.ai.deskai.studio_authoring import generic_actions
from huf.ai.deskai.studio_authoring.component_packaging import COMPONENT_ID
from huf.ai.deskai.studio_authoring.generic_packaging import generic_component

KIND = "data_table"
_COLUMN_KINDS = {"text", "date", "badge", "link"}
_DATE_FIELDTYPES = {"Date", "Datetime"}
_ROW_ACTIONS = {"return_book"}
_MAX_COLUMNS = 6
COLUMN = obj(
	{"field": FIELD_NAME, "label": string(40), "kind": enum(sorted(_COLUMN_KINDS)), "route": string(None, "page route; link columns only")},
	["field", "label"],
)
OPENS = string(None, "route of a record page in this app, e.g. /customers/:customer; the whole row opens that record")
LOAD_MORE = {"type": "boolean", "description": "true: a Load more button after `limit` rows and the true total beside the title"}
OVERDUE = obj({"date_field": string(None, "Date/Datetime field in the binding's fields")}, ["date_field"])
SPEC = obj(
	{
		"kind": enum([KIND]),
		"binding": BINDING_ID,
		"columns": array(COLUMN, 1, _MAX_COLUMNS),
		"title": string(80),
		"row_action": string(None, "id of a declared set_field/transition action (or return_book)"),
		"select": {"type": "boolean", "description": "true to let a row be selected (feeds detail_panel)"},
		"opens": OPENS,
		"load_more": LOAD_MORE,
		"overdue": OVERDUE,
		"nulls_last": string(None, "Date field of the binding; records without a date sort last"),
		"empty": EMPTY,
		"recent_rail": {"type": "boolean", "description": "Set by work_queue: show a compact recently updated list in the desktop rail"},
	},
	["kind", "binding", "columns"],
	"Table of records.",
)

_MONTHS = "['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']"


def guest_blocked(block: dict) -> bool:
	return True


def check_page(blocks: list[dict]) -> None:
	if sum(block["kind"] == KIND for block in blocks) > 3:
		raise ContractError("A page can have at most three tables")


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	binding = ctx.binding_rows.get(row["binding"])
	if binding is None:
		raise ContractError("Table references an unknown data source")
	result: dict[str, Any] = {"kind": "data_table", "binding": binding["id"]}
	if "title" in row:
		result["title"] = _label(row["title"], 80)
	fields = ctx.field_map(binding["doctype"])
	columns = []
	for column in _list(row["columns"], 1, _MAX_COLUMNS, "table columns"):
		item = spec_object(column, COLUMN)
		if item["field"] not in binding["fields"]:
			raise ContractError("Table column fields must be fields of the table's data source")
		kind = item.get("kind", "text")
		if kind not in _COLUMN_KINDS:
			raise ContractError("Table column kind must be text, date, badge or link")
		if kind == "date" and item["field"] not in {"creation", "modified"} and getattr(fields.get(item["field"]), "fieldtype", None) not in _DATE_FIELDTYPES:
			raise ContractError("Date columns must use a Date or Datetime field")
		if kind == "link":
			if item.get("route") not in ctx.routes:
				raise ContractError("Link columns need the route of a page in this app")
		elif "route" in item:
			raise ContractError("Only link columns take a route")
		normal = {"field": item["field"], "label": _label(item["label"], 40), "kind": kind}
		if kind == "link":
			normal["route"] = item["route"]
		columns.append(normal)
	if len({c["field"] for c in columns}) != len(columns):
		raise ContractError("Table columns must not repeat a field")
	result["columns"] = columns
	if "row_action" in row:
		action = ctx.action_rows.get(row["row_action"])
		if action is None or (action["id"] not in _ROW_ACTIONS and action["kind"] not in generic_actions.ROW_KINDS):
			raise ContractError("Table row action must be return_book or a declared set_field/transition action")
		if action["doctype"] != binding["doctype"]:
			raise ContractError("Table row action must act on the table's data source DocType")
		if action["kind"] in generic_actions.ROW_KINDS and action["field"] not in binding["fields"]:
			raise ContractError("Table data source must include the field the row action changes")
		result["row_action"] = action["id"]
	if "select" in row:
		if row["select"] is not True:
			raise ContractError("Table select must be true")
		result["select"] = True
	if "opens" in row:
		if "select" in row:
			raise ContractError("Use opens (go to the record page) or select (show it beside the table), not both")
		result["opens"] = check_opens(row["opens"], ctx, binding["doctype"])
	if row.get("load_more") is True:
		if f"{binding['id']}_total" in ctx.binding_ids:
			raise ContractError("A data source ID collides with a generated total count")
		result["load_more"] = True
	if "overdue" in row:
		flag = spec_object(row["overdue"], OVERDUE)
		date_field = flag["date_field"]
		if date_field not in binding["fields"]:
			raise ContractError("Overdue date_field must be a field of the table's data source")
		if getattr(fields.get(date_field), "fieldtype", None) not in _DATE_FIELDTYPES:
			raise ContractError("Overdue date_field must be a Date or Datetime field")
		result["overdue"] = {"date_field": date_field}
	if "nulls_last" in row:
		last = row["nulls_last"]
		if last not in binding["fields"] or getattr(fields.get(last), "fieldtype", None) not in _DATE_FIELDTYPES:
			raise ContractError("Table nulls_last must be a Date or Datetime field of the table's data source")
		result["nulls_last"] = last
	if "empty" in row:
		result["empty"] = empty_state.validate(row["empty"], ctx)
	if row.get("recent_rail") is True:
		result["recent_rail"] = True
	return result


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	ctx.add_list_resource(binding)
	ctx.binding = binding
	if block.get("select"):
		ctx.add_variable(f"selected_{binding['id']}", "Object", "null")
	return [_data_table(block, binding, ctx.actions, ctx.index, ctx.header_primary, ctx.titles[binding["id"]], ctx)]


def _grid_columns(columns: list[dict], row_action: bool) -> str:
	tracks = ["minmax(0, 2fr)" if i == 0 else "minmax(0, 1fr)" for i in range(len(columns))]
	if row_action:
		tracks.append("96px")
	return " ".join(tracks)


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


def _rows_expression(name: str, nulls_last: str | None) -> str:
	if not nulls_last:
		return f"{{{{ {name}.data }}}}"
	rows = f"({name}.data || [])"
	return f"{{{{ {rows}.filter((r) => r.{nulls_last}).concat({rows}.filter((r) => !r.{nulls_last})) }}}}"


_CLOSED_STATUSES = "['Returned', 'Closed', 'Done', 'Cancelled', 'Completed']"


def _overdue_expression(block: dict, binding: dict) -> str:
	"""Date before today and, when the source has a status field, that status still open."""
	item = f"dataItem.{block['overdue']['date_field']}"
	condition = f"{item} && {item}.slice(0, 10) < new Date().toISOString().slice(0, 10)"
	if "status" in binding["fields"]:
		condition += f" && !{_CLOSED_STATUSES}.includes(dataItem.status)"
	return f"{{{{ !!({condition}) }}}}"


def _badge_theme_expression(field: str) -> str:
	item = f"dataItem.{field}"
	return (
		f"{{{{ {item} === 'Overdue' ? 'red' : ({item} === 'Returned' ? 'green' : "
		f"({item} === 'On Loan' || {item} === 'Issued' ? 'blue' : 'gray')) }}}}"
	)


def _phone_badge(columns: list[dict]) -> str | None:
	"""Field of the one badge a phone row has room for; further badge columns join the meta line as text."""
	return next((c["field"] for c in columns[1:] if c["kind"] == "badge"), None)


def _cell(column: dict, index: int, position: int, titles: dict, overdue: str = "", styled: bool = False, phone_badge: str | None = None) -> dict:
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
			**({"baseStyles": {"fontSize": "13px", "fontWeight": "600", "minHeight": "24px"}} if styled else {}),
		}
	elif kind == "link":
		inner = {
			"componentId": f"{cell_id}-link",
			"componentName": "Button",
			"componentProps": {"label": f"{{{{ {value} }}}}", "route": column["route"], "variant": "ghost"},
			**({"baseStyles": {"minHeight": "32px"}, "mobileStyles": {"minHeight": "40px"}} if styled else {}),
		}
	else:
		inner = _text(f"{cell_id}-text", f"{{{{ {value} }}}}", "p", "text-base", {"color": color})
	children = [inner]
	if lead and overdue:
		inner = {
			"componentId": f"{cell_id}-lead",
			"componentName": "div",
			"baseStyles": {"display": "flex", "alignItems": "center", "gap": "8px", "minWidth": "0px"},
			"children": [
				inner,
				{
					"componentId": f"{cell_id}-overdue",
					"componentName": "Badge",
					"visibilityCondition": overdue,
					"componentProps": {"label": "Overdue", "theme": "red", "variant": "subtle", "size": "md"},
					"baseStyles": {"fontSize": "13px", "fontWeight": "600"},
				},
			],
		}
		children = [inner]
	cell = {
		"componentId": cell_id,
		"componentName": "div",
		"baseStyles": {"minWidth": "0px", "overflow": "hidden"},
		"children": children,
	}
	# Phone list item: first column is the title line, the first badge sits right of it, and the other
	# columns are folded into the meta line, so their own cells hide.
	if lead:
		cell["tabletStyles"] = {"gridColumn": "1", "gridRow": "1"}
	elif field == phone_badge:
		cell["tabletStyles"] = {"gridColumn": "2", "gridRow": "1", "justifySelf": "end"}
	else:
		cell["tabletStyles"] = {"display": "none"}
	return cell


def _row_controls(row_action: str, actions: dict, index: int, ctx) -> dict:
	spec = actions[row_action]
	block_id = f"row-action-{index}-controls"
	if spec["kind"] in generic_actions.ROW_KINDS:
		return generic_component(ctx, spec, block_id, {"row": "{{ dataItem.name }}"})
	return {
		"componentId": block_id,
		"componentName": COMPONENT_ID,
		"isStudioComponent": True,
		"componentProps": {"actions": [row_action], "loan": "{{ dataItem.name }}"},
	}


def _meta_line(columns: list[dict], index: int, titles: dict, styled: bool = False) -> dict | None:
	parts = []
	for column in columns[1:]:
		if column["field"] == _phone_badge(columns):
			continue
		parts.append(_date_value(column["field"]) if column["kind"] == "date" else _value(column["field"], titles))
	if not parts:
		return None
	line = _text(
		f"meta-{index}",
		f"{{{{ [{', '.join(parts)}].filter(Boolean).join(' \u00b7 ') }}}}",
		"p",
		"text-sm",
		{"color": "var(--ink-gray-7)", "display": "none", "gridColumn": "1", "gridRow": "2", **({"fontSize": "13px"} if styled else {})},
	)
	line["tabletStyles"] = {"display": "block", "gridColumn": "1", "gridRow": "2"}
	return line


def _data_table(block: dict, binding: dict, actions: dict, index: int, header_primary: bool, titles: dict, ctx) -> dict:
	columns = block["columns"]
	styled = bool(ctx is not None and ctx.navigation_style)
	name = binding["id"]
	row_action = block.get("row_action")
	template = _grid_columns(columns, bool(row_action))
	grid = {"display": "grid", "gridTemplateColumns": template, "columnGap": "16px", "alignItems": "center", "width": "100%"}
	head_cells = [
		{
			"componentId": f"head-{index}-{position}",
			"componentName": "div",
			"baseStyles": {"minWidth": "0px"},
			"children": [_text(f"head-{index}-{position}-text", col["label"], "p", "text-sm", {"color": "var(--ink-gray-7)", **({"fontSize": "13px"} if styled else {})})],
		}
		for position, col in enumerate(columns, start=1)
	]
	overdue = _overdue_expression(block, binding) if "overdue" in block else ""
	row_cells = [_cell(col, index, position, titles, overdue, styled, _phone_badge(columns)) for position, col in enumerate(columns, start=1)]
	if overdue:
		row_cells.append(
			{
				"componentId": f"row-tint-{index}",
				"componentName": "div",
				"visibilityCondition": overdue,
				"baseStyles": {
					"position": "absolute",
					"top": "0px",
					"right": "-8px",
					"bottom": "0px",
					"left": "-8px",
					"backgroundColor": "var(--surface-red-1)",
					"borderRadius": "6px",
					"pointerEvents": "none",
					"zIndex": "-1",
				},
			}
		)
	meta = _meta_line(columns, index, titles, styled)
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
				_row_controls(row_action, actions, index, ctx)
			],
		}
		if actions[row_action]["kind"] == "transition":
			spec = actions[row_action]
			expected = " && ".join([f"dataItem.{spec['field']} !== {spec['to']!r}", *([f"{spec['from']!r}.includes(dataItem.{spec['field']})"] if spec["from"] else [])])
			action_cell["visibilityCondition"] = f"{{{{ {expected} }}}}"
		elif actions[row_action]["kind"] == "set_field":
			action_cell["visibilityCondition"] = f"{{{{ dataItem.{actions[row_action]['field']} !== {actions[row_action]['value']!r} }}}}"
		elif "status" in binding["fields"]:
			action_cell["visibilityCondition"] = "{{ dataItem.status !== 'Returned' }}"
		row_cells.append(action_cell)
	if "opens" in block:
		for cell, col in zip(row_cells, columns, strict=False):
			if col["kind"] == "link":
				_rows.lift(cell)
		if row_action:
			_rows.lift(row_cells[-1])
		row_cells.append(_rows.row_link(block["opens"], index, _value(columns[0]["field"], titles)))
	layered = overdue or "opens" in block
	row = {
		"componentId": f"row-{index}",
		"componentName": "div",
		"baseStyles": {"minHeight": "48px", "padding": "8px 0px", **grid, **_HAIRLINE, **({"position": "relative", "isolation": "isolate"} if layered else {})},
		"tabletStyles": {
			"gridTemplateColumns": "minmax(0, 1fr) auto",
			"columnGap": "12px",
			"rowGap": "4px",
			"padding": "12px 0px",
			"minHeight": "60px",
		},
		"children": row_cells,
	}
	if block.get("select"):
		# Clicking a row stores it in the page variable a detail_panel reads.
		row["baseStyles"]["cursor"] = "pointer"
		row["componentEvents"] = {
			"click": {"event": "click", "action": "Run Script", "script": f"selected_{name}.value = dataItem"}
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
				"componentProps": {"data": _rows_expression(name, block.get("nulls_last")), "dataKey": "name"},
				# Studio's Repeater root is a wrapping flex row; force a single full-width column.
				"baseStyles": {"display": "flex", "flexDirection": "column", "flexWrap": "nowrap", "gap": "0px", "width": "100%"},
				"children": [row],
			},
		],
	}
	section = []
	total = ctx.add_total(name) if block.get("load_more") else ""
	if "title" in block:
		section.append(_text(f"table-{index}-title", _rows.total_title(block["title"], total) if total else block["title"], "h2", "text-lg", {"fontWeight": "600", "color": "var(--ink-gray-8)"}))
	section += [table, *([_rows.more_footer(name, total, binding["limit"], index)] if total else []), *empty_state.compile(block, ctx)]
	return {
		"componentId": f"data-table-{index}",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "12px", "width": "100%"},
		"children": section,
	}
