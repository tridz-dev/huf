"""Studio block registry.

To add a primitive: create blocks/<kind>.py (see README.md) and add one import and one
REGISTRY line below. validator.py and layout.py dispatch through REGISTRY and need no edits.
"""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.blocks import (
	action_button,
	board,
	chart,
	data_table,
	empty_state,
	heading,
	page_header,
	record_list,
	schedule,
	stat_cards,
)

REGISTRY = {
	heading.KIND: heading,
	record_list.KIND: record_list,
	page_header.KIND: page_header,
	stat_cards.KIND: stat_cards,
	data_table.KIND: data_table,
	action_button.KIND: action_button,
	empty_state.KIND: empty_state,
	board.KIND: board,
	schedule.KIND: schedule,
	chart.KIND: chart,
}


def top_level(kind) -> object | None:
	"""Return the module for a kind a page layout may list, else None."""
	module = REGISTRY.get(kind) if isinstance(kind, str) else None
	return module if module is not None and getattr(module, "TOP_LEVEL", True) else None
