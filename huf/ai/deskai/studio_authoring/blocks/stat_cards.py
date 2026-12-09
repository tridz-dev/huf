"""Stat strip: up to four server-side counts of a data source."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._render import _text
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, _list, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain

KIND = "stat_cards"
_TONES = {"gray", "blue", "green", "orange", "red"}
_MAX_STAT_CARDS = 4
CARD = obj({"label": string(40), "binding": BINDING_ID, "tone": enum(sorted(_TONES))}, ["label", "binding"])
SPEC = obj({"kind": enum([KIND]), "cards": array(CARD, 1, _MAX_STAT_CARDS)}, ["kind", "cards"], "Row of 1-4 count cards.")

_TONE_INK = {
	"gray": "var(--ink-gray-9)",
	"blue": "var(--ink-blue-5)",
	"green": "var(--ink-green-5)",
	"orange": "var(--ink-amber-5)",
	"red": "var(--ink-red-5)",
}


def guest_blocked(block: dict) -> bool:
	return True


def check_page(blocks: list[dict]) -> None:
	if sum(block["kind"] == KIND for block in blocks) > 1:
		raise ContractError("A page can have at most one stat strip")


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	cards = []
	for card in _list(row["cards"], 1, _MAX_STAT_CARDS, "stat cards"):
		item = spec_object(card, CARD)
		if item["binding"] not in ctx.binding_ids:
			raise ContractError("Stat card references an unknown data source")
		tone = item.get("tone", "gray")
		if tone not in _TONES:
			raise ContractError("Stat card tone must be gray, blue, green, orange or red")
		if f"{item['binding']}_count" in ctx.binding_ids:
			raise ContractError("A data source ID collides with a generated stat count")
		cards.append({"label": _label(item["label"], 40), "binding": item["binding"], "tone": tone})
	return {"kind": "stat_cards", "cards": cards}


def compile(block: dict, ctx) -> list[dict]:
	names = [ctx.add_count_resource(ctx.bindings[card["binding"]]) for card in block["cards"]]
	return [_stat_cards(block, names, ctx.index, bool(ctx.navigation_style), getattr(ctx, "rail", False))]


def _label_row(index: int, position: int, card: dict, styled: bool) -> dict:
	label = _text(f"stat-{index}-{position}-label", card["label"], "p", "text-sm", {"color": "var(--ink-gray-7)"})
	if card["tone"] == "gray":
		return label
	dot = {"componentId": f"stat-{index}-{position}-dot", "componentName": "div", "baseStyles": {"width": "8px", "height": "8px", "borderRadius": "9999px", "flex": "none", "backgroundColor": _TONE_INK[card["tone"]]}}
	return {"componentId": f"stat-{index}-{position}-head", "componentName": "div", "baseStyles": {"display": "flex", "flexDirection": "row", "alignItems": "center", "gap": "6px"}, "children": [dot, label]}


def _stat_cards(block: dict, resource_names: list[str], index: int, styled: bool = False, rail: bool = False) -> dict:
	cells = []
	for position, (card, name) in enumerate(zip(block["cards"], resource_names, strict=True), start=1):
		first = position == 1
		cells.append(
			{
				"componentId": f"stat-{index}-{position}",
				"componentName": "div",
				"baseStyles": {
					"display": "flex",
					"flexDirection": "column",
					"gap": "4px",
					"flex": "1 1 0px",
					"minWidth": "120px",
					"padding": "0px 24px 0px 0px" if first else "0px 24px",
					"borderWidth": "0px" if first else "0px 0px 0px 1px",
					"borderColor": "var(--outline-gray-1)",
					"borderStyle": "solid",
				},
				"mobileStyles": {"flex": "1 1 40%", "padding": "0px 12px 0px 0px", "borderWidth": "0px"},
				"children": [
					_label_row(index, position, card, styled),
					_text(
						f"stat-{index}-{position}-value",
						f"{{{{ String({name}.data ?? '-') }}}}",
						"p",
						"text-3xl",
						{"fontWeight": "600", "color": "var(--ink-gray-9)"},
					),
				],
			}
		)
	if rail:
		for cell in cells:
			cell["baseStyles"] = {
				"display": "flex",
				"flexDirection": "column",
				"gap": "4px",
				"flex": "1 1 auto",
				"minWidth": "120px",
				"padding": "14px 16px",
				"borderWidth": "1px",
				"borderColor": "var(--outline-gray-1)",
				"borderStyle": "solid",
				"borderRadius": "8px",
			}
			cell["tabletStyles"] = {"flex": "1 1 40%"}
			cell["mobileStyles"] = {"flex": "1 1 40%", "padding": "12px"}
		return {
			"componentId": f"stats-{index}",
			"componentName": "div",
			"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "12px"},
			"tabletStyles": {"flexDirection": "row", "flexWrap": "wrap"},
			"children": cells,
		}
	return {
		"componentId": f"stats-{index}",
		"componentName": "div",
		"baseStyles": {
			"display": "flex",
			"flexDirection": "row",
			"flexWrap": "wrap",
			"gap": "16px 0px",
			"padding": "16px 0px",
			"borderWidth": "1px 0px 1px 0px",
			"borderColor": "var(--outline-gray-1)",
			"borderStyle": "solid",
		},
		"children": cells,
	}
