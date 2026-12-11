"""Filter chips: one Select field's options as a single-choice chip row filtering a data source."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._bound import bind_filter, binding_filter_fields
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _object, array, enum, obj, spec_object, string

KIND = "filter_chips"
SPEC = obj({"kind": enum([KIND]), "binding": BINDING_ID, "field": string(None, "Select field of the binding's DocType"), "options": array(string(), 0, 8, "normalized output only: must equal the field's options")}, ["kind", "binding", "field"], "Chips filtering a binding by one Select field.")

_MAX_OPTIONS = 8


def guest_blocked(block: dict) -> bool:
	return True


def check_page(blocks: list[dict]) -> None:
	from huf.ai.deskai.studio_authoring.blocks import flatten

	flat = flatten(blocks)
	seen = [(b["binding"], b["field"]) for b in flat if b["kind"] == KIND]
	if len(seen) != len(set(seen)):
		raise ContractError("A field can have at most one chip filter")
	searched = {(b["binding"], b["fields"][0]) for b in flat if b["kind"] == "search"}
	if searched & set(seen):
		raise ContractError("A field cannot have both a search box and chip filter")


def validate(raw: Any, ctx) -> dict[str, Any]:
	# `options` is accepted so normalized output re-validates; it must equal the field's own options.
	row = spec_object(raw, SPEC)
	binding = ctx.binding_rows.get(row["binding"])
	if binding is None:
		raise ContractError("Chips reference an unknown data source")
	field = row["field"]
	df = ctx.field_map(binding["doctype"]).get(field) if isinstance(field, str) else None
	if df is None or getattr(df, "fieldtype", None) != "Select":
		raise ContractError("Chip filters need a Select field of the data source's DocType")
	if field in binding_filter_fields(binding):
		raise ContractError("Chip field is already filtered by the data source")
	options = [o.strip() for o in str(getattr(df, "options", "") or "").split("\n") if o.strip()]
	if not 1 <= len(options) <= _MAX_OPTIONS or any(c in o for o in options for c in "<>{}'\"\\"):
		raise ContractError(f"Chip fields need between 1 and {_MAX_OPTIONS} plain options")
	if "options" in row and row["options"] != options:
		raise ContractError("Chip options come from the field and cannot be set")
	return {"kind": KIND, "binding": binding["id"], "field": field, "options": options}


def compile(block: dict, ctx) -> list[dict]:
	binding = ctx.bindings[block["binding"]]
	variable = ctx.add_variable(f"chip_{binding['id']}_{block['field']}", "String", '""')
	bind_filter(ctx, binding, block["field"], "=", f"{variable} || null")
	options = [{"value": "", "label": "All"}, *({"value": o, "label": o} for o in block["options"])]
	return [
		{
			"componentId": f"chips-{ctx.index}",
			"componentName": "div",
			"baseStyles": {"display": "flex", "maxWidth": "100%", "overflowX": "auto"},
			"children": [
				{
					"componentId": f"chips-{ctx.index}-buttons",
					"componentName": "TabButtons",
					"componentProps": {"options": options, "modelValue": {"$type": "variable", "name": variable}},
					"baseStyles": {"flex": "none"},
				}
			],
		}
	]
