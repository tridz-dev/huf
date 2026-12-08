"""Compile helpers shared by every block module."""

# ruff: noqa: TRY003

from __future__ import annotations

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.component_packaging import COMPONENT_ID

_HAIRLINE = {"borderWidth": "0px 0px 1px 0px", "borderColor": "var(--outline-gray-1)", "borderStyle": "solid"}
_ACTION_LABELS = {"issue_book": "Issue a book", "return_book": "Return a book"}


def _text(block_id: str, text: str, tag: str, size: str, styles: dict | None = None) -> dict:
	block = {
		"componentId": block_id,
		"componentName": "TextBlock",
		"componentProps": {"text": text, "tag": tag, "fontSize": size},
	}
	if styles:
		block["baseStyles"] = styles
	return block


def _trigger(action_id: str, block_id: str, variant: str) -> dict:
	"""The packaged lending component in button mode: opens its typed form in a panel."""
	if action_id not in _ACTION_LABELS:
		raise ContractError("Studio action does not resolve to a fixed lending control")
	return {
		"componentId": block_id,
		"componentName": COMPONENT_ID,
		"isStudioComponent": True,
		"componentProps": {"actions": [action_id], "trigger": _ACTION_LABELS[action_id], "variant": variant},
	}
