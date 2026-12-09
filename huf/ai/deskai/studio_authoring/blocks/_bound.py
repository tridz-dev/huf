"""Helpers for blocks that bind a page variable into a data source's filters."""

# ruff: noqa: TRY003

from __future__ import annotations

from huf.ai.deskai.contracts import ContractError


def bind_filter(ctx, binding: dict, field: str, operator: str, expression: str) -> None:
	"""Add `field operator {{ expression }}` to the binding's list resource (nullish values are dropped by Studio)."""
	ctx.add_list_resource(binding)
	for resource in ctx.resources:
		if resource.get("resource_name") == binding["id"] and resource.get("resource_type") == "Document List":
			if field in resource["filters"]:
				raise ContractError("A data source field can be filtered by one control only")
			resource["filters"][field] = [operator, f"{{{{ {expression} }}}}"]
			return
	raise ContractError("Data source resource was not compiled")


def binding_filter_fields(binding: dict) -> set[str]:
	return {condition[0] for condition in binding["filters"]}
