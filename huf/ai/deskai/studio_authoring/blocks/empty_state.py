"""Empty state shown by a data table when its data source has no rows.

Nested block: it is validated and compiled by data_table, never listed on a page.
"""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._render import _text, _trigger
from huf.ai.deskai.studio_authoring.blocks._util import _object, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain

KIND = "empty_state"
TOP_LEVEL = False
SPEC = obj({"title": string(80), "caption": string(160), "cta": string(None, "id of a declared action")}, ["title"], "Shown when a table has no rows.")



def validate(raw: Any, ctx) -> dict[str, Any]:
	empty = spec_object(raw, SPEC)
	normal_empty = {"title": _label(empty["title"], 80)}
	if "caption" in empty:
		normal_empty["caption"] = _plain(empty["caption"], 160)
	if "cta" in empty:
		if empty["cta"] not in ctx.action_rows:
			raise ContractError("Empty state button references an unknown typed action")
		normal_empty["cta"] = empty["cta"]
	return normal_empty


def compile(block: dict, ctx) -> list[dict]:
	"""block is the owning data_table block; ctx.binding is its data source."""
	return [_empty_state(block, ctx.binding, ctx.actions, ctx.index, ctx.header_primary, ctx)]


def _empty_state(block: dict, binding: dict, actions: dict, index: int, header_primary: bool, ctx=None) -> dict:
	styled = bool(ctx is not None and ctx.navigation_style)
	empty = block.get("empty") or {"title": f"No {binding['doctype'].lower()} records yet"}
	children = [
		{
			"componentId": f"empty-{index}-icon",
			"componentName": "div",
			"baseStyles": {
				"display": "flex",
				"padding": "12px",
				"borderRadius": "9999px",
				"backgroundColor": "var(--surface-gray-2)",
				"color": "var(--ink-gray-7)",
			},
			"children": [
				{
					"componentId": f"empty-{index}-icon-glyph",
					"componentName": "Icon",
					"componentProps": {"icon": "lucide-inbox"},
				}
			],
		},
		_text(f"empty-{index}-title", empty["title"], "p", "text-base", {"color": "var(--ink-gray-7)"}),
	]
	if "caption" in empty:
		children.append(_text(f"empty-{index}-caption", empty["caption"], "p", "text-sm", {"color": "var(--ink-gray-7)", **({"fontSize": "13px"} if styled else {})}))
	if "cta" in empty:
		if empty["cta"] not in actions:
			raise ContractError("Studio action does not resolve to a fixed lending control")
		# The header already carries the page's one solid primary; the CTA then steps down.
		children.append(_trigger(empty["cta"], f"empty-{index}-cta", "subtle" if header_primary else "solid", ctx))
	name = binding["id"]
	return {
		"componentId": f"empty-{index}",
		"componentName": "div",
		"visibilityCondition": f"{{{{ !{name}.loading && ({name}.data || []).length === 0 }}}}",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "column",
			"alignItems": "center",
			"textAlign": "center",
			"gap": "12px",
			"padding": "32px 0px" if styled else "64px 0px",
		},
		"mobileStyles": {"padding": "40px 0px"},
		"children": children,
	}
