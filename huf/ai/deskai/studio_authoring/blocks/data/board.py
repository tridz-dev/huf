"""Read-only kanban board: one column per Select option, cards of a data source's records."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._render import _text, date_or_text, linked_value
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _list, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks.data._viz import binding_field, field_def, known_binding, select_options

KIND = "board"
_MAX_META = 3
_FIT_COLUMNS = 4
SPEC = obj(
	{
		"kind": enum([KIND]),
		"binding": BINDING_ID,
		"group_by": string(None, "Select field of the binding; one column per option"),
		"title_field": FIELD_NAME,
		"meta_fields": array(FIELD_NAME, 0, _MAX_META),
		"badge_field": FIELD_NAME,
		"columns": array(string(), 1, None, "normalized output only: the group field's options"),
	},
	["kind", "binding", "group_by", "title_field"],
	"Kanban board grouped by a Select field.",
)



def guest_blocked(block: dict) -> bool:
	return True


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	binding = known_binding(ctx, row["binding"])
	group = binding_field(ctx, row, row["group_by"], "Board group field")
	columns = select_options(field_def(ctx, binding, group, {"Select"}, "Board group field"))
	title = binding_field(ctx, row, row["title_field"], "Board title field")
	meta = [binding_field(ctx, row, f, "Board meta field") for f in _list(row.get("meta_fields", []), 0, _MAX_META, "meta fields")]
	if len(set(meta)) != len(meta) or title in meta:
		raise ContractError("Board meta fields must be distinct from each other and the title")
	block = {"kind": KIND, "binding": row["binding"], "group_by": group, "title_field": title, "meta_fields": meta, "columns": columns}
	if "badge_field" in row:
		block["badge_field"] = binding_field(ctx, row, row["badge_field"], "Board badge field")
	return block


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	ctx.add_list_resource(binding)
	i = ctx.index
	columns = []
	for n, option in enumerate(block["columns"], start=1):
		rows = f"{{{{ ({binding['id']}.data || []).filter(r => r.{block['group_by']} === '{option}') }}}}"
		columns.append(_column(block, binding, option, rows, i, n, len(block["columns"]) <= _FIT_COLUMNS, getattr(ctx, "titles", {}).get(binding["id"], {})))
	many = len(columns) > _FIT_COLUMNS
	strip = {
		"componentId": f"board-{i}",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "row", "gap": "12px", "width": "100%", "overflowX": "auto", "alignItems": "flex-start", "paddingBottom": "8px"},
		"children": columns,
	}
	if not many:
		return [strip]
	# More than four columns scroll sideways; a right-edge fade shows there is more.
	strip["baseStyles"]["scrollbarWidth"] = "thin"
	return [
		{
			"componentId": f"board-{i}-scroll",
			"componentName": "div",
			"baseStyles": {"position": "relative", "width": "100%", "minWidth": "0px", "maxWidth": "100%"},
			"children": [
				strip,
				{
					"componentId": f"board-{i}-fade",
					"componentName": "div",
					"baseStyles": {"position": "absolute", "top": "0px", "right": "0px", "bottom": "8px", "width": "32px", "pointerEvents": "none", "background": "linear-gradient(to right, transparent, var(--surface-base))"},
				},
			],
		}
	]


def _column(block: dict, binding: dict, option: str, rows: str, i: int, n: int, fit: bool = False, titles: dict | None = None) -> dict:
	card_children = [_text(f"board-{i}-{n}-title", f"{{{{ {linked_value(block['title_field'], titles or {})} }}}}", "p", "text-base", {"color": "var(--ink-gray-8)"})]
	card_children += [
		_text(f"board-{i}-{n}-meta-{m}", f"{{{{ {date_or_text('dataItem.' + f)} }}}}", "p", "text-sm", {"color": "var(--ink-gray-7)"})
		for m, f in enumerate(block["meta_fields"], start=1)
	]
	if "badge_field" in block:
		card_children.append(
			{
				"componentId": f"board-{i}-{n}-badge",
				"componentName": "Badge",
				"componentProps": {"label": f"{{{{ {date_or_text('dataItem.' + block['badge_field'])} }}}}", "theme": "gray", "variant": "subtle", "size": "md"},
				"baseStyles": {"alignSelf": "flex-start"},
			}
		)
	card = {
		"componentId": f"board-{i}-{n}-card",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "4px", "padding": "12px", "background": "var(--surface-elevation-1)", "border": "1px solid var(--outline-gray-1)", "borderRadius": "8px"},
		"children": card_children,
	}
	return {
		"componentId": f"board-{i}-{n}",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "8px", "flex": "1 1 0px" if fit else "0 0 280px", "minWidth": "0px" if fit else "280px", "padding": "12px", "background": "var(--surface-gray-1)", "borderRadius": "12px"},
		"mobileStyles": {"flex": "0 0 260px", "minWidth": "260px"},
		"children": [
			_text(f"board-{i}-{n}-head", option, "p", "text-sm", {"color": "var(--ink-gray-7)", "fontWeight": "600"}),
			{
				"componentId": f"board-{i}-{n}-cards",
				"componentName": "Repeater",
				"componentProps": {"data": rows, "dataKey": binding["fields"][0], "emptyStateMessage": "Nothing here"},
				"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "8px", "width": "100%"},
				"children": [card],
			},
		],
	}
