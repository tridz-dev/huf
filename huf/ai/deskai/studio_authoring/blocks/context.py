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
