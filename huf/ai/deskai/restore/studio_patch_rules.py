"""Allowlists for Studio draft patches: which style props, keywords and values a patch may set."""

from __future__ import annotations

import re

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
