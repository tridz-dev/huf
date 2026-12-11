"""Page header archetype: title, optional subtitle and one primary action."""

# ruff: noqa: TRY003

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._render import _text, _trigger
from huf.ai.deskai.studio_authoring.blocks._util import _object, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain

KIND = "page_header"
PRIMARY_ACTION = obj({"action": string(None, "id of a declared action")}, ["action"])
PRIMARY_LINK = obj({"route": string(None, "route of a page in this app"), "label": string(40)}, ["route", "label"])
SPEC = obj(
	{
		"kind": enum([KIND]),
		"title": string(80),
		"subtitle": string(160),
		"primary_action": obj(
			{"action": string(None, "id of a declared action (use this OR route+label)"), "route": string(None, "page route"), "label": string(40)},
			[],
			"Either {action} or {route, label}.",
		),
	},
	["kind", "title"],
	"Page title with an optional single primary action. Must be the first block and at most one per page.",
)



def guest_blocked(block: dict) -> bool:
	return "action" in block.get("primary_action", {})


def check_page(blocks: list[dict]) -> None:
	headers = [i for i, block in enumerate(blocks) if block["kind"] == KIND]
	if len(headers) > 1:
		raise ContractError("A page can have at most one page header")
	if headers and headers[0] != 0:
		raise ContractError("The page header must be the first block on the page")


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	result: dict[str, Any] = {"kind": "page_header", "title": _label(row["title"], 80)}
	if "subtitle" in row:
		result["subtitle"] = _plain(row["subtitle"], 160)
	if "primary_action" in row:
		primary = row["primary_action"]
		if isinstance(primary, Mapping) and "action" in primary:
			primary = spec_object(primary, PRIMARY_ACTION)
			if primary["action"] not in ctx.action_ids:
				raise ContractError("Page header action references an unknown typed action")
			result["primary_action"] = {"action": primary["action"]}
		else:
			primary = spec_object(primary, PRIMARY_LINK)
			if primary["route"] not in ctx.routes:
				raise ContractError("Page header link must point at a page in this app")
			result["primary_action"] = {"route": primary["route"], "label": _label(primary["label"], 40)}
	return result


def compile(block: dict, ctx) -> list[dict]:
	out = [_page_header(block, ctx.actions, ctx)]
	if not ctx.navigation_style:
		legacy_nav = ctx.legacy_navigation()
		if legacy_nav:
			out.append(legacy_nav)
	return out


def _page_header(block: dict, actions: dict, ctx=None) -> dict:
	title_column = {
		"componentId": "page-header-text",
		"componentName": "div",
		"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "4px", "minWidth": "0px"},
		"children": [
			_text("page-header-title", block["title"], "h1", "text-2xl", {"fontWeight": "600", "color": "var(--ink-gray-9)"}),
			*(
				[_text("page-header-subtitle", block["subtitle"], "p", "text-p-base", {"color": "var(--ink-gray-7)"})]
				if "subtitle" in block
				else []
			),
		],
	}
	children = [title_column]
	primary = block.get("primary_action")
	if primary and "action" in primary:
		if primary["action"] not in actions:
			raise ContractError("Studio action does not resolve to a fixed lending control")
		children.append(_trigger(primary["action"], "page-header-primary", "solid", ctx))
	elif primary:
		children.append(
			{
				"componentId": "page-header-primary",
				"componentName": "Button",
				"componentProps": {"label": primary["label"], "route": primary["route"], "variant": "solid"},
				**({"baseStyles": {"minHeight": "36px", "fontSize": "14px"}, "mobileStyles": {"minHeight": "44px"}} if ctx is not None and ctx.navigation_style else {}),
			}
		)
	return {
		"componentId": "page-header",
		"componentName": "div",
		"originalElement": "header",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "row",
			"alignItems": "center",
			"justifyContent": "space-between",
			"flexWrap": "wrap",
			"gap": "16px",
			"minHeight": "48px",
		},
		"mobileStyles": {"gap": "12px"},
		"children": children,
	}
