"""Plain repeater of one data source's records."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._render import _text
from huf.ai.deskai.studio_authoring.blocks._util import _object

KIND = "record_list"


def guest_blocked(block: dict) -> bool:
	return True


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = _object(raw, {"kind", "binding"})
	if row["binding"] not in ctx.binding_ids:
		raise ContractError("Page list references an unknown data source")
	return dict(row)


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	ctx.add_list_resource(binding)
	return [_record_list(binding, ctx.index)]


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
