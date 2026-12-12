"""Helpers shared by the board, schedule and chart blocks."""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib

from huf.ai.deskai.contracts import ContractError

SELECT_OPTIONS_MAX = 12


def binding_field(ctx, block: dict, name: str, label: str) -> str:
	"""A field the block reads must be one of the binding's loaded fields."""
	binding = ctx.binding_rows[block["binding"]]
	if name not in binding["fields"]:
		raise ContractError(f"{label} must be one of the data source fields")
	return name


def known_binding(ctx, binding_id) -> dict:
	if binding_id not in ctx.binding_ids:
		raise ContractError("Block references an unknown data source")
	return ctx.binding_rows[binding_id]


def field_def(ctx, binding: dict, name: str, types: set[str], label: str):
	field = ctx.field_map(binding["doctype"]).get(name)
	if field is None or field.fieldtype not in types:
		raise ContractError(f"{label} must be a {' or '.join(sorted(types))} field")
	return field


def select_options(field) -> list[str]:
	options = [o.strip() for o in (getattr(field, "options", "") or "").split("\n") if o.strip()]
	if not 1 <= len(options) <= SELECT_OPTIONS_MAX or any(c in o for o in options for c in "<>{}'\"\\`"):
		raise ContractError(f"A Select field used here needs 1 to {SELECT_OPTIONS_MAX} plain options")
	return options


def api_resource(ctx, name: str, url: str, params: dict) -> None:
	identity = ":".join((ctx.plan["app"]["slug"], ctx.page["id"], name))
	if any(r["resource_name"] == name for r in ctx.resources):
		return
	ctx.resources.append(
		{
			"name": f"deskai-{hashlib.sha256(identity.encode()).hexdigest()}",
			"resource_type": "API Resource",
			"resource_name": name,
			"url": url,
			"method": "POST",
			"params": params,
			"auto": 1,
		}
	)
