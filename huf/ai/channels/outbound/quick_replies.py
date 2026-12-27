# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Quick-reply payloads for a ``send.message`` template step (``config.quick_replies``, rest of Q-8).

A template's quick-reply button answers the business with the button's text unless the send names a payload. A step
that wants to know which record a tap was about (``pay:INV-1038``) maps the button's index to a payload:
``{"0": "pay:{{record}}", "1": {"$from": "trigger.record.name"}}``. Values are literals or references, kept as such on
the outbox row and resolved from the run again at delivery, like ``parameters``. Each index must be a quick-reply
button of the template; a payload is at most 256 characters.
"""

from __future__ import annotations

from huf.ai.channels.outbound.param_binder import ParamUnbound

SUB_TYPE = "quick_reply"
MAX_PAYLOAD_CHARS = 256
MAX_BUTTONS = 10
#: Key of the resolved list in the values a delivery hands to the transport (never a slot name).
VALUES_KEY = "__quick_replies"


def valid(refs) -> bool:
	"""A map of 1-10 button indexes ("0"-"9") to values."""
	if not isinstance(refs, dict) or not 0 < len(refs) <= MAX_BUTTONS:
		return False
	return all(isinstance(k, (str, int)) and str(k).isdigit() and int(k) < MAX_BUTTONS for k in refs)


def indexes(refs: dict) -> list[int]:
	return sorted(int(k) for k in refs)


def resolve(refs: dict, resolver) -> list[dict]:
	"""``button_params`` for the send: ``[{"index", "sub_type": "quick_reply", "text": payload}]`` in index order.

	Raises ParamUnbound when a value is not text or a number, is empty, or is longer than 256 characters.
	"""
	out = []
	for key in sorted(refs, key=lambda k: int(k)):
		value = resolver(refs[key])
		text = "" if isinstance(value, bool) or not isinstance(value, (str, int, float)) else str(value)
		if not text.strip() or len(text) > MAX_PAYLOAD_CHARS:
			raise ParamUnbound(f"quick_replies.{key}")
		out.append({"index": int(key), "sub_type": SUB_TYPE, "text": text})
	return out


def template_problem(template: dict | None, refs: dict) -> str | None:
	"""``template_params_invalid`` when an index is not a quick-reply button of the template; None when it fits or is unknown."""
	if not template:
		return None  # the guard refuses an unknown template
	buttons = (template.get("parameters") or {}).get("buttons") or []
	allowed = {b.get("index") for b in buttons if b.get("sub_type") == SUB_TYPE}
	return None if set(indexes(refs)) <= allowed else "template_params_invalid"


def values(refs: dict, resolver) -> dict:
	"""``{VALUES_KEY: button_params}`` for a delivery, or ``{}`` without quick replies. Raises ParamUnbound."""
	return {VALUES_KEY: resolve(refs, resolver)} if refs else {}
