"""What a list of records can do beyond showing one page: open a record, load more rows, tell the true count."""

from __future__ import annotations

import hashlib
import json

from huf.ai.deskai.studio_authoring.blocks._render import _text
from huf.ai.deskai.studio_authoring.blocks._routes import path_js

_COUNT_URL = "/api/method/frappe.client.get_count"
_ABOVE_LINK = {"position": "relative", "zIndex": "2"}


def row_link(route: str, index, label: str) -> dict:
	"""A real link stretched over the row: works by click, tap, keyboard and "open in new tab"."""
	path = path_js(route, "dataItem.name")
	return {
		"componentId": f"row-open-{index}",
		"componentName": "a",
		"attributes": {
			"href": f"{{{{ router.resolve({path}).href }}}}",
			"aria-label": f"{{{{ 'Open ' + ({label} || dataItem.name) }}}}",
		},
		"baseStyles": {"position": "absolute", "top": "0px", "right": "0px", "bottom": "0px", "left": "0px", "zIndex": "1", "borderRadius": "6px"},
		"componentEvents": {
			"click.exact.prevent": {"event": "click.exact.prevent", "action": "Run Script", "script": f"router.push({path})"}
		},
	}


def lift(cell: dict) -> dict:
	"""Keep a cell's own button usable above the row link."""
	cell["baseStyles"] = {**cell.get("baseStyles", {}), **_ABOVE_LINK}
	return cell


def total_title(title: str, total: str) -> str:
	return f"{title} {{{{ typeof {total}.data === 'number' ? '(' + {total}.data + ')' : '' }}}}"


def more_footer(name: str, total: str, step: int, index) -> dict:
	"""`Showing 20 of 57` and a button. It widens the first page instead of appending one, so a changed filter stays right."""
	shown = f"({name}.data || []).length"
	known = f"typeof {total}.data === 'number'"
	return {
		"componentId": f"more-{index}",
		"componentName": "div",
		"visibilityCondition": f"{{{{ {shown} > 0 }}}}",
		"baseStyles": {"display": "flex", "flexDirection": "row", "flexWrap": "wrap", "alignItems": "center", "justifyContent": "space-between", "gap": "12px", "minHeight": "40px"},
		"children": [
			_text(
				f"more-{index}-count",
				f"{{{{ 'Showing ' + {shown} + ({known} ? ' of ' + Math.max({total}.data, {shown}) : '') }}}}",
				"p",
				"text-sm",
				{"color": "var(--ink-gray-7)"},
			),
			{
				"componentId": f"more-{index}-button",
				"componentName": "Button",
				"visibilityCondition": f"{{{{ {known} ? {shown} < {total}.data : {name}.hasNextPage }}}}",
				"componentProps": {"label": "Load more", "variant": "outline", "size": "md", "loading": f"{{{{ {name}.list.loading }}}}"},
				"mobileStyles": {"minHeight": "44px"},
				"componentEvents": {
					"click": {
						"event": "click",
						"action": "Run Script",
						"script": f"{name}.update({{ start: 0, pageLength: {name}.pageLength + {step} }}); {name}.reload()",
					}
				},
			},
		],
	}


def total_resource(plan: dict, page: dict, binding: dict, resources: list[dict]) -> dict:
	"""Server-side count under the list's filters as compiled, including the ones a control on the page sets."""
	name = f"{binding['id']}_total"
	filters = next(r["filters"] for r in resources if r["resource_name"] == binding["id"] and r["resource_type"] == "Document List")
	pairs = ", ".join(f"[{_js(field)}, [{_js(operator)}, {_js(value)}]]" for field, (operator, value) in filters.items())
	identity = ":".join((plan["app"]["slug"], page["id"], name))
	return {
		"name": f"deskai-{hashlib.sha256(identity.encode()).hexdigest()}",
		"resource_type": "API Resource",
		"resource_name": name,
		"url": _COUNT_URL,
		"method": "POST",
		"params": {
			"doctype": binding["doctype"],
			# A control that is not set gives null; Studio drops that filter from the list, so the count drops it too.
			"filters": f"{{{{ Object.fromEntries([{pairs}].filter((f) => f[1][1] != null)) }}}}",
		},
		"auto": 1,
	}


def _js(value) -> str:
	"""A filter operand as JS: the control's own expression, or a literal that cannot close the binding."""
	if isinstance(value, str) and value.startswith("{{ ") and value.endswith(" }}"):
		return f"({value[3:-3]})"
	return json.dumps(value).replace("{", "\\u007b").replace("}", "\\u007d")
