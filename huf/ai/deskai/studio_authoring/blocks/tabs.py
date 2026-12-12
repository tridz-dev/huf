"""Tabs: up to five labelled sections that nest other registered blocks (one level only)."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._util import BINDING_ID, FIELD_NAME, _list, _object, array, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring.blocks._util import _label
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain

KIND = "tabs"
_MAX_TABS = 5
_MAX_BLOCKS = 6
_NOT_NESTABLE = {KIND, "page_header"}
TAB = obj(
	{"label": string(30), "blocks": array({"type": "object", "x-hook": "nested_block", "description": "A block (not tabs or page_header)."}, 1, _MAX_BLOCKS)},
	["label", "blocks"],
)
SPEC = obj({"kind": enum([KIND]), "tabs": array(TAB, 1, _MAX_TABS)}, ["kind", "tabs"], "Tabbed container of other blocks.")



def nested(block: dict) -> list[dict]:
	return [inner for tab in block["tabs"] for inner in tab["blocks"]]


def guest_blocked(block: dict) -> bool:
	from huf.ai.deskai.studio_authoring.blocks import top_level

	return any(getattr(top_level(b["kind"]), "guest_blocked", lambda _b: False)(b) for b in nested(block))


def check_page(blocks: list[dict]) -> None:
	from huf.ai.deskai.studio_authoring.blocks import flatten, stat_cards
	from huf.ai.deskai.studio_authoring.blocks.data import data_table

	if sum(b["kind"] == KIND for b in blocks) > 1:
		raise ContractError("A page can have at most one tab set")
	if any(b["kind"] == KIND for b in blocks):
		# Page-wide limits count nested blocks too.
		flat = flatten(blocks)
		data_table.check_page(flat)
		stat_cards.check_page(flat)


def validate(raw: Any, ctx) -> dict[str, Any]:
	from huf.ai.deskai.studio_authoring.blocks import top_level

	row = spec_object(raw, SPEC)
	tabs = []
	for tab in _list(row["tabs"], 1, _MAX_TABS, "tabs"):
		tab = spec_object(tab, TAB)
		blocks = []
		for inner in _list(tab["blocks"], 1, _MAX_BLOCKS, "tab blocks"):
			kind = inner.get("kind") if isinstance(inner, dict) else None
			module = top_level(kind)
			if module is None or kind in _NOT_NESTABLE:
				raise ContractError("Tabs cannot contain this component")
			blocks.append(module.validate(inner, ctx))
		tabs.append({"label": _label(tab["label"], 30), "blocks": blocks})
	if len({t["label"].casefold() for t in tabs}) != len(tabs):
		raise ContractError("Tab labels must be unique")
	return {"kind": KIND, "tabs": tabs}


def compile(block: dict, ctx) -> list[dict]:
	from huf.ai.deskai.studio_authoring.blocks import REGISTRY

	index = ctx.index
	variable = ctx.add_variable(f"tab_{index}", "String", '"t1"')
	options = [{"value": f"t{n}", "label": tab["label"]} for n, tab in enumerate(block["tabs"], start=1)]
	panels = []
	for n, tab in enumerate(block["tabs"], start=1):
		children = []
		for m, inner in enumerate(tab["blocks"], start=1):
			ctx.index = f"{index}t{n}b{m}"  # unique component IDs inside nested blocks
			children.extend(REGISTRY[inner["kind"]].compile(inner, ctx))
		ctx.index = index
		panels.append(
			{
				"componentId": f"tab-{index}-{n}",
				"componentName": "div",
				"visibilityCondition": f"{{{{ {variable} === 't{n}' }}}}",
				"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "16px", "width": "100%"},
				"children": children,
			}
		)
	strip = {
		"componentId": f"tabs-{index}-strip",
		"componentName": "div",
		"baseStyles": {"display": "flex", "maxWidth": "100%", "overflowX": "auto"},
		"children": [
			{
				"componentId": f"tabs-{index}-buttons",
				"componentName": "TabButtons",
				"componentProps": {"options": options, "modelValue": {"$type": "variable", "name": variable}},
				"baseStyles": {"flex": "none"},
			}
		],
	}
	return [
		{
			"componentId": f"tabs-{index}",
			"componentName": "div",
			"baseStyles": {"display": "flex", "flexDirection": "column", "gap": "16px", "width": "100%"},
			"children": [strip, *panels],
		}
	]
