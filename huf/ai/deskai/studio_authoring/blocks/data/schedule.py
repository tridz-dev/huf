"""Agenda grouped by day (Today, Tomorrow, dated); overdue items flagged red."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.studio_authoring.blocks._render import _HAIRLINE, _text, date_or_text, linked_value
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks.data._viz import binding_field, field_def, known_binding

KIND = "schedule"
SPEC = obj(
	{"kind": enum([KIND]), "binding": BINDING_ID, "date_field": string(None, "Date/Datetime field"), "title_field": FIELD_NAME},
	["kind", "binding", "date_field", "title_field"],
	"Records grouped by day.",
)


_TODAY = "new Date().toLocaleDateString('en-CA')"
_TOMORROW = "new Date(Date.now() + 86400000).toLocaleDateString('en-CA')"


def guest_blocked(block: dict) -> bool:
	return True


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	binding = known_binding(ctx, row["binding"])
	date = binding_field(ctx, row, row["date_field"], "Schedule date field")
	field_def(ctx, binding, date, {"Date", "Datetime"}, "Schedule date field")
	title = binding_field(ctx, row, row["title_field"], "Schedule title field")
	return {"kind": KIND, "binding": row["binding"], "date_field": date, "title_field": title}


def _groups(binding_id: str, date: str) -> str:
	"""Expression: rows sorted by date, grouped into [{day, label, overdue, items}]."""
	return (
		"{{ Object.values((" + binding_id + ".data || []).filter(r => r." + date + ")"
		".sort((a, b) => String(a." + date + ").localeCompare(String(b." + date + ")))"
		".reduce((g, r) => { const d = String(r." + date + ").slice(0, 10); (g[d] = g[d] || { day: d, "
		"label: d === " + _TODAY + " ? 'Today' : d === " + _TOMORROW + " ? 'Tomorrow' : " + date_or_text("d") + ", "
		"overdue: d < " + _TODAY + ", items: [] }).items.push(r); return g; }, {})) }}"
	)


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	ctx.add_list_resource(binding)
	i = ctx.index
	item = {
		"componentId": f"schedule-{i}-item",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "row", "alignItems": "center", "justifyContent": "space-between", "gap": "8px", "minHeight": "44px", "padding": "8px 0px", **_HAIRLINE},
		"children": [
			_text(f"schedule-{i}-title", f"{{{{ {linked_value(block['title_field'], getattr(ctx, 'titles', {}).get(binding['id'], {}))} }}}}", "p", "text-base", {"color": "var(--ink-gray-8)"}),
		],
	}
	day = {
		"componentId": f"schedule-{i}-day",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "4px", "width": "100%"},
		"children": [
			{
				"componentId": f"schedule-{i}-head",
				"componentName": "div",
				"baseStyles": {"display": "flex", "flexDirection": "row", "alignItems": "center", "gap": "8px"},
				"children": [
					_text(f"schedule-{i}-label", "{{ dataItem.label }}", "p", "text-sm", {"color": "var(--ink-gray-7)", "fontWeight": "600", **({"fontSize": "13px"} if getattr(ctx, "navigation_style", None) else {})}),
					{
						"componentId": f"schedule-{i}-overdue",
						"componentName": "Badge",
						"componentProps": {"label": "Overdue", "theme": "red", "variant": "subtle", "size": "md"},
						"baseStyles": {"fontSize": "13px", "fontWeight": "600"},
						"visibilityCondition": "{{ dataItem.overdue }}",
					},
				],
			},
			{
				"componentId": f"schedule-{i}-items",
				"componentName": "Repeater",
				"componentProps": {"data": "{{ dataItem.items }}", "dataKey": block["title_field"]},
				"baseStyles": {"display": "flex", "flexDirection": "column", "width": "100%"},
				"children": [item],
			},
		],
	}
	return [
		{
			"componentId": f"schedule-{i}",
			"componentName": "Repeater",
			"componentProps": {
				"data": _groups(binding["id"], block["date_field"]),
				"dataKey": "day",
				"emptyStateMessage": "Nothing scheduled.",
			},
			"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "20px", "width": "100%"},
			"children": [day],
		}
	]
