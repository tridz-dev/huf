"""Chart of record counts grouped by one field, on Studio's native chart components."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._render import _text
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain
from huf.ai.deskai.studio_authoring.blocks.data._viz import api_resource, field_def, known_binding

KIND = "chart"
_CHARTS = {"bar": "BarChart", "line": "LineChart", "donut": "DonutChart"}
_GROUPABLE = {"Select", "Link", "Check", "Data"}
_URL = "/api/method/frappe.client.get_list"
_MAX_GROUPS = 50
SPEC = obj(
	{
		"kind": enum([KIND]),
		"binding": BINDING_ID,
		"chart_kind": enum(sorted(_CHARTS)),
		"group_by": string(None, "Select/Link/Check/Data field"),
		"aggregate": enum(["count"]),
		"title": string(80),
	},
	["kind", "binding", "chart_kind", "group_by"],
	"Count of records grouped by a field.",
)



def guest_blocked(block: dict) -> bool:
	return True


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	binding = known_binding(ctx, row["binding"])
	if row["chart_kind"] not in _CHARTS:
		raise ContractError("Chart kind must be bar, line or donut")
	if row.get("aggregate", "count") != "count":
		raise ContractError("Charts only support the count aggregate")
	group = row["group_by"]
	field_def(ctx, binding, group if isinstance(group, str) else "", _GROUPABLE, "Chart group field")
	if f"{row['binding']}_by_{group}" in ctx.binding_ids:
		raise ContractError("A data source ID collides with a generated chart resource")
	block = {"kind": KIND, "binding": row["binding"], "chart_kind": row["chart_kind"], "group_by": group, "aggregate": "count"}
	if "title" in row:
		block["title"] = _label(row["title"], 80)
	return block


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	name = f"{binding['id']}_by_{block['group_by']}"
	api_resource(
		ctx,
		name,
		_URL,
		{
			"doctype": binding["doctype"],
			"fields": [block["group_by"], {"COUNT": "*", "as": "count"}],
			"filters": {f: [op, v] for f, op, v in binding["filters"]},
			"group_by": block["group_by"],
			"order_by": "count desc",
			"limit_page_length": _MAX_GROUPS,
		},
	)
	i = ctx.index
	data = f"{{{{ {name}.data || [] }}}}"
	if block["chart_kind"] == "donut":
		props = {"data": data, "category": block["group_by"], "value": "count"}
	else:
		props = {"data": data, "x": block["group_by"], "y": "count", "yAxis": {"integer": True}}
	children = []
	if "title" in block:
		children.append(_text(f"chart-{i}-title", block["title"], "p", "text-lg", {"fontWeight": "600", "color": "var(--ink-gray-8)"}))
	children.append(
		{
			"componentId": f"chart-{i}-plot",
			"componentName": _CHARTS[block["chart_kind"]],
			"componentProps": props,
			"baseStyles": {"width": "100%", "height": "280px"},
		}
	)
	return [
		{
			"componentId": f"chart-{i}",
			"componentName": "div",
			"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "12px", "width": "100%", "maxWidth": "896px"},
			"children": children,
		}
	]
