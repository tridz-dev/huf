"""Allowlists for Studio draft patches, and the tree helpers every Studio draft reader shares."""

from __future__ import annotations

import re
from typing import Any

COLOR_PROPS = frozenset(
	{
		"color",
		"backgroundColor",
		"borderColor",
		"borderTopColor",
		"borderBottomColor",
		"borderLeftColor",
		"borderRightColor",
		"outlineColor",
		"fill",
		"stroke",
		"caretColor",
		"textDecorationColor",
	}
)
LAYOUT_PROPS = frozenset(
	{
		"display",
		"flexDirection",
		"flexWrap",
		"alignItems",
		"justifyContent",
		"textAlign",
		"gap",
		"rowGap",
		"columnGap",
		"padding",
		"paddingTop",
		"paddingBottom",
		"paddingLeft",
		"paddingRight",
		"margin",
		"marginTop",
		"marginBottom",
		"marginLeft",
		"marginRight",
		"width",
		"minWidth",
		"maxWidth",
		"height",
		"minHeight",
		"maxHeight",
		"flex",
		"fontSize",
		"fontWeight",
		"lineHeight",
		"borderRadius",
		"borderWidth",
		"borderStyle",
		"border",
		"borderTop",
		"borderBottom",
		"opacity",
		"overflow",
		"position",
		"textTransform",
		"whiteSpace",
	}
)
STYLE_PROPS = COLOR_PROPS | LAYOUT_PROPS
STYLE_KEYWORDS = frozenset(
	{
		"auto",
		"none",
		"flex",
		"grid",
		"block",
		"inline",
		"inline-flex",
		"row",
		"column",
		"wrap",
		"nowrap",
		"center",
		"start",
		"end",
		"flex-start",
		"flex-end",
		"space-between",
		"space-around",
		"stretch",
		"left",
		"right",
		"solid",
		"dashed",
		"normal",
		"bold",
		"hidden",
		"visible",
		"relative",
		"static",
		"uppercase",
		"lowercase",
		"capitalize",
		"inherit",
		"initial",
		"100%",
	}
)
LENGTH = re.compile(r"^-?\d{1,4}(?:\.\d{1,3})?(?:px|rem|em|%|vh|vw|ch)?$")
TOKEN = re.compile(r"^var\(--[a-z][a-z0-9-]{0,60}\)$")
BREAKPOINTS = {"base": "baseStyles", "mobile": "mobileStyles", "tablet": "tabletStyles"}
FILTER_OPERATORS = frozenset(
	{"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "is", "between"}
)

MAX_DEPTH = 24
# Elements that render as a plain div. Pages compiled before every layout div named its element carry none, or
# "main", "nav" or "section"; Studio renders those as divs too.
_DIV_ELEMENTS = (None, "", "div", "main", "nav", "section")


def child_lists(block: dict) -> list[list]:
	"""The block's child lists: ``children``, then each component slot's blocks (as Studio's walk_blocks reads them)."""
	lists = [block["children"]] if isinstance(block.get("children"), list) else []
	slots = block.get("componentSlots")
	for slot in slots.values() if isinstance(slots, dict) else ():
		if isinstance(slot, dict) and isinstance(slot.get("slotContent"), list):
			lists.append(slot["slotContent"])
	return lists


def walk(blocks: list):
	for block in blocks:
		yield block
		for siblings in child_lists(block):
			yield from walk(siblings)


def valid_tree(blocks: Any, depth: int = 0, max_depth: int | None = MAX_DEPTH) -> bool:
	return (
		isinstance(blocks, list)
		and (max_depth is None or depth <= max_depth)
		and all(
			isinstance(block, dict)
			and ("children" not in block or isinstance(block["children"], list))
			and all(valid_tree(siblings, depth + 1, max_depth) for siblings in child_lists(block))
			for block in blocks
		)
	)


def is_text_section(block: dict) -> bool:
	"""True for a container whose text can be edited as a section."""
	element = block.get("originalElement")
	return element in _DIV_ELEMENTS if block.get("componentName") == "div" else (
		block.get("componentName") == "container" and element == "div"
	)
