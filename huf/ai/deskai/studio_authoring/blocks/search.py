"""Search box: a text input whose page variable filters a data source with `like`."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._bound import bind_filter, binding_filter_fields
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _list, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain

KIND = "search"
SPEC = obj({"kind": enum([KIND]), "binding": BINDING_ID, "fields": array(FIELD_NAME, 1, 1, "exactly one text field"), "placeholder": string(60)}, ["kind", "binding", "fields"], "Search box filtering a binding's list.")

_TEXT_FIELDTYPES = {"Data", "Small Text", "Text", "Long Text", "Link", "Select", "Read Only"}


def guest_blocked(block: dict) -> bool:
	return True


def check_page(blocks: list[dict]) -> None:
	from huf.ai.deskai.studio_authoring.blocks import flatten

	seen = [b["binding"] for b in flatten(blocks) if b["kind"] == KIND]
	if len(seen) != len(set(seen)):
		raise ContractError("A data source can have at most one search box")


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	binding = ctx.binding_rows.get(row["binding"])
	if binding is None:
		raise ContractError("Search references an unknown data source")
	fields = _list(row["fields"], 1, 1, "search fields")  # Frappe list filters are AND-only, so one field.
	meta = ctx.field_map(binding["doctype"])
	field = fields[0]
	if not isinstance(field, str) or field not in binding["fields"]:
		raise ContractError("Search fields must be fields of the data source")
	if getattr(meta.get(field), "fieldtype", None) not in _TEXT_FIELDTYPES:
		raise ContractError("Search fields must be text fields")
	if field in binding_filter_fields(binding):
		raise ContractError("Search field is already filtered by the data source")
	result = {"kind": KIND, "binding": binding["id"], "fields": [field]}
	if "placeholder" in row:
		result["placeholder"] = _plain(row["placeholder"], 60)
	return result


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	variable = ctx.add_variable(f"search_{binding['id']}", "String", '""')
	bind_filter(ctx, binding, block["fields"][0], "like", f"'%' + ({variable} || '') + '%'")
	return [
		{
			"componentId": f"search-{ctx.index}",
			"componentName": "div",
			"baseStyles": {"width": "100%", "maxWidth": "360px"},
			"tabletStyles": {"maxWidth": "100%"},
			"children": [
				{
					"componentId": f"search-{ctx.index}-input",
					"componentName": "FormControl",
					"componentProps": {
						"type": "search",
						"placeholder": block.get("placeholder", "Search"),
						"modelValue": {"$type": "variable", "name": variable},
						"size": "lg",
					},
					"baseStyles": {"fontSize": "14px"},
				}
			],
		}
	]
