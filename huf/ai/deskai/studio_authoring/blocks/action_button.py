"""Lending action trigger rendered through the packaged lending component."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._util import _object, enum, obj, spec_object, string
from huf.ai.deskai.studio_authoring import generic_actions
from huf.ai.deskai.studio_authoring.component_packaging import COMPONENT_ID
from huf.ai.deskai.studio_authoring.generic_packaging import generic_component

KIND = "action_button"
SPEC = obj({"kind": enum([KIND]), "action": string(None, "id of an action declared in actions")}, ["kind", "action"], "Button that runs a declared action.")



def guest_blocked(block: dict) -> bool:
	return True


def check_page(blocks: list[dict]) -> None:
	if blocks and blocks[0]["kind"] == "page_header" and "primary_action" in blocks[0] and any(block["kind"] == KIND for block in blocks):
		raise ContractError("A page can have only one primary action: use the header action or a button, not both")


def validate(raw: Any, ctx) -> dict[str, Any]:
	row = spec_object(raw, SPEC)
	if row["action"] not in ctx.action_ids:
		raise ContractError("Page button references an unknown typed action")
	return {"kind": KIND, "action": row["action"]}


def compile(block: dict, ctx) -> list[dict]:
	action = ctx.actions.get(block["action"])
	if action is None:
		raise ContractError("Studio action does not resolve to a fixed lending control")
	if action["kind"] in generic_actions.GENERIC_KINDS:
		return [generic_component(ctx, action, f"generic-actions-{ctx.index}", {"trigger": action["label"], "variant": "solid"})]
	return [_lending_controls(block["action"], action, ctx.index)]


def _lending_controls(action_id: str, action: dict, index: int) -> dict:
	if action_id not in {"issue_book", "return_book"} or action.get("id") != action_id:
		raise ContractError("Studio action does not resolve to a fixed lending control")
	return {
		"componentId": f"lending-controls-{index}",
		"componentName": COMPONENT_ID,
		"isStudioComponent": True,
		"componentProps": {"actions": [action_id]},
		"baseStyles": {"width": "100%"},
	}
