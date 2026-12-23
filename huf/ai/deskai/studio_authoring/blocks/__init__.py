"""Studio block registry.

To add a primitive: create blocks/<kind>.py (see README.md) and add one import and one
REGISTRY line below. validator.py and layout.py dispatch through REGISTRY and need no edits.
"""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.blocks.data import board, chart, data_table, record, record_list, schedule  # noqa: F401
from huf.ai.deskai.studio_authoring.blocks import (
	action_button,
	detail_panel,
	empty_state,
	filter_chips,
	heading,
	page_header,
	search,
	stat_cards,
	tabs,
)

REGISTRY = {
	heading.KIND: heading,
	record_list.KIND: record_list,
	page_header.KIND: page_header,
	stat_cards.KIND: stat_cards,
	data_table.KIND: data_table,
	action_button.KIND: action_button,
	empty_state.KIND: empty_state,
	detail_panel.KIND: detail_panel,
	search.KIND: search,
	filter_chips.KIND: filter_chips,
	tabs.KIND: tabs,
	board.KIND: board,
	schedule.KIND: schedule,
	chart.KIND: chart,
	record.KIND: record,
}


def top_level(kind) -> object | None:
	"""Return the module for a kind a page layout may list, else None."""
	module = REGISTRY.get(kind) if isinstance(kind, str) else None
	return module if module is not None and getattr(module, "TOP_LEVEL", True) else None


def flatten(blocks: list[dict]) -> list[dict]:
	"""Every block in order, including blocks nested by a container block (a module's optional `nested(block)`)."""
	out: list[dict] = []
	for block in blocks:
		out.append(block)
		nested = getattr(REGISTRY.get(block["kind"]), "nested", None)
		if nested:
			out.extend(flatten(nested(block)))
	return out
