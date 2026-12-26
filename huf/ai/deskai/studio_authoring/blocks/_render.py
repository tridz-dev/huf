"""Compile helpers shared by every block module."""

# ruff: noqa: TRY003

from __future__ import annotations

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import generic_actions
from huf.ai.deskai.studio_authoring.component_packaging import COMPONENT_ID
from huf.ai.deskai.studio_authoring.generic_packaging import generic_component

_HAIRLINE = {"borderWidth": "0px 0px 1px 0px", "borderColor": "var(--outline-gray-1)", "borderStyle": "solid"}
_ACTION_LABELS = {"issue_book": "Issue a book", "return_book": "Return a book"}


_MONTHS = "['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']"


def date_or_text(expr: str) -> str:
	"""JS expression: an ISO date/datetime value as `9 Dec 2026` (same as table dates), anything else as-is."""
	s = f"String({expr})"
	iso = f"({expr} != null && {s}.length >= 10 && {s}[4] === '-' && {s}[7] === '-' && !isNaN(+{s}.slice(0, 4)))"
	pretty = f"(+{s}.slice(8, 10)) + ' ' + {_MONTHS}[+{s}.slice(5, 7) - 1] + ' ' + {s}.slice(0, 4)"
	return f"({iso} ? {pretty} : ({expr} ?? ''))"


def linked_value(field: str, titles: dict) -> str:
	"""JS expression for a row field; a Link field shows its target title, falling back to the stored ID.

	Frappe drops joined columns the viewer cannot read, hence the fallback.
	"""
	if field in titles:
		return f"(dataItem.{titles[field][0]} || dataItem.{field})"
	return f"dataItem.{field}"


def _text(block_id: str, text: str, tag: str, size: str, styles: dict | None = None) -> dict:
	block = {
		"componentId": block_id,
		"componentName": "TextBlock",
		"componentProps": {"text": text, "tag": tag, "fontSize": size},
	}
	if size == "text-sm":
		styles = {"fontSize": "13px", **(styles or {})}
	if styles:
		block["baseStyles"] = styles
	return block


def _trigger(action_id: str, block_id: str, variant: str, ctx=None) -> dict:
	"""The packaged lending component in button mode: opens its typed form in a panel.

	With ctx and a generic action (create_doc), the generic actions component renders instead.
	"""
	if ctx is not None and action_id in ctx.actions and ctx.actions[action_id]["kind"] in generic_actions.GENERIC_KINDS:
		return generic_component(ctx, ctx.actions[action_id], block_id, {"trigger": ctx.actions[action_id]["label"], "variant": variant})
	if action_id not in _ACTION_LABELS:
		raise ContractError("Studio action does not resolve to a fixed lending control")
	return {
		"componentId": block_id,
		"componentName": COMPONENT_ID,
		"isStudioComponent": True,
		"componentProps": {"actions": [action_id], "trigger": _ACTION_LABELS[action_id], "variant": variant},
	}


def mark_containers(nodes: list[dict]) -> list[dict]:
	"""Name the element of every layout div: Studio's editor treats a div as a container only when it is set."""
	for node in nodes:
		if node.get("componentName") == "div":
			node.setdefault("originalElement", "div")
		mark_containers(node.get("children") or [])
	return nodes
