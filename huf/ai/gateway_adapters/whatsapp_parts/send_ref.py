# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Which flow step sent a message: ``biz_opaque_callback_data`` on every Graph send made inside a step.

Graph hands ``biz_opaque_callback_data`` back on the message's status webhooks. A flow's ``tool.call`` step runs its tool
inside :func:`step_ref`, and every send payload built for the Graph API (bridge or direct) picks the reference up through
:func:`apply`, unless the payload already carries one (broadcasts set their own).
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Any

MAX_REF_CHARS = 256  # Meta's limit on biz_opaque_callback_data

_step_ref: contextvars.ContextVar = contextvars.ContextVar("huf_whatsapp_step_ref", default="")
_last_payload: contextvars.ContextVar = contextvars.ContextVar("huf_whatsapp_last_payload", default=None)


@contextmanager
def step_ref(ref: Any):
	"""Stamp the sends made inside the block with ``ref`` (a flow node id)."""
	token = _step_ref.set(str(ref or "").strip()[:MAX_REF_CHARS])
	try:
		yield
	finally:
		_step_ref.reset(token)


def current() -> str:
	return _step_ref.get()


def apply(payload: dict[str, Any]) -> dict[str, Any]:
	"""Add the current step reference to a ``/messages`` payload that has none; returns the payload."""
	ref = _step_ref.get()
	if ref and isinstance(payload, dict) and not payload.get("biz_opaque_callback_data"):
		payload["biz_opaque_callback_data"] = ref
	_last_payload.set(payload)  # the sent copy (``sent_copy.keep``) reads the body that was posted last
	return payload


def flow_step() -> str:
	"""The id of the flow step that is calling a tool right now, or '' (an agent, or no flow)."""
	from huf.ai.flow.tool_executor import _ambient_run_context

	ctx = _ambient_run_context.get()
	return str((getattr(ctx, "extra", None) or {}).get("flow_node_id") or "")


def run_in_step(fn, gateway: str, *args):
	"""Call ``fn(*args)`` (a tool action returning JSON text) stamped with the calling flow step, and remember the
	message id it sent so the delivery statuses can name the run (``huf.ai.events.send_trace``)."""
	step = flow_step()
	with step_ref(step):
		_last_payload.set(None)
		raw = fn(*args)
	_keep_sent_copy(raw, gateway)
	if step:
		from huf.ai.events import send_trace
		from huf.ai.flow.tool_executor import _ambient_run_context

		wamid = send_trace.wamid_of(raw)
		ctx = _ambient_run_context.get()
		if wamid:
			send_trace.remember(gateway, wamid, str((getattr(ctx, "extra", None) or {}).get("flow_run") or ""), step)
	return raw


def _keep_sent_copy(raw, gateway: str) -> None:
	"""A tool action that posted a message: keep its text on a sandbox gateway (``sent_copy.keep``). Never raises."""
	payload = _last_payload.get()
	if not payload or not gateway:
		return
	try:
		from huf.ai.events import send_trace
		from huf.ai.gateway_adapters.whatsapp_parts import sent_copy
		from huf.ai.tools.whatsapp import _graph_root

		wamid = send_trace.wamid_of(raw)
		if wamid:
			sent_copy.keep(gateway, _graph_root(gateway), payload, wamid)
	except Exception:  # noqa: BLE001 - a log must never fail a send
		pass
