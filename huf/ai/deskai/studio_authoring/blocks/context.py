"""Context objects handed to block modules. See README.md for the field reference."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class BlockValidationContext:
	binding_ids: set[str]
	binding_rows: dict[str, dict[str, Any]]
	action_ids: set[str]
	action_rows: dict[str, dict[str, Any]]
	routes: set[str]
	field_map: Callable[[str], dict[str, Any]]
	# Record page route -> DocType it shows. `routes` holds only pages a plain link can open.
	record_routes: dict[str, str | None] = field(default_factory=dict)


@dataclass
class BlockCompileContext:
	plan: dict
	page: dict
	bindings: dict[str, dict]
	actions: dict[str, dict]
	navigation_style: str | None
	has_header: bool
	header_primary: bool
	titles: dict[str, dict]
	resources: list[dict]
	add_list_resource: Callable[[dict], None]
	add_count_resource: Callable[[dict], str]
	legacy_navigation: Callable[[], dict | None]
	index: int = 0
	binding: dict | None = field(default=None)

	rail: bool = False
	variables: list[dict] = field(default_factory=list)
	# Binding ids whose full record count the page shows; their count source is added after every control is bound.
	totals: list[str] = field(default_factory=list)

	def add_total(self, binding_id: str) -> str:
		if binding_id not in self.totals:
			self.totals.append(binding_id)
		return f"{binding_id}_total"

	def add_variable(self, name: str, variable_type: str, initial: str) -> str:
		"""Declare a page variable (deduped by name); initial is the JSON text Studio stores."""
		if not any(v["variable_name"] == name for v in self.variables):
			self.variables.append({"variable_name": name, "variable_type": variable_type, "initial_value": initial})
		return name
