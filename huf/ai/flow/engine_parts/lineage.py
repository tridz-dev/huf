"""Which gateway a flow run descends from (Q-54).

A gateway run that writes a row can start a document-event run (a Data Table record rule, for example a reminder three
days after an invoice). That run has no Gateway Event of its own, yet it belongs to the same customer journey. While a
run executes, :func:`running` marks it as the current run; a document event fired by one of its writes records
:func:`origin` (the gateway and the run) in the new run's ``_trigger.origin``. The origin is transitive: a run started
by a row that a descendant wrote names the same gateway. The sandbox clock (``channels/reset/clock.py``) uses it to
move the waiting runs of a gateway's journeys. ``_trigger`` is engine-owned for Doc Event runs, so callers cannot forge it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

import frappe

_current: ContextVar[str | None] = ContextVar("huf_flow_run_current", default=None)


@contextmanager
def running(flow_run_name: str) -> Iterator[None]:
	token = _current.set(flow_run_name)
	try:
		yield
	finally:
		_current.reset(token)


def origin_gateway(trigger_payload) -> str | None:
	"""The gateway recorded in a run's ``trigger_payload`` (``_trigger.origin.gateway``), or None."""
	try:
		payload = json.loads(trigger_payload) if isinstance(trigger_payload, str) else trigger_payload
	except ValueError:
		return None
	trigger = payload.get("_trigger") if isinstance(payload, dict) else None
	found = (trigger or {}).get("origin") if isinstance(trigger, dict) else None
	return found.get("gateway") if isinstance(found, dict) else None


def origin() -> dict | None:
	"""``{"gateway", "run"}`` for the run executing now when it descends from a gateway, else None. Never raises."""
	name = _current.get()
	if not name:
		return None
	try:
		row = frappe.db.get_value("Agent Flow Run", name, ["gateway_event", "trigger_payload"], as_dict=True)
		if not row:
			return None
		gateway = frappe.db.get_value("Gateway Event", row.gateway_event, "gateway") if row.gateway_event else None
		gateway = gateway or origin_gateway(row.trigger_payload)
	except Exception:
		return None
	return {"gateway": gateway, "run": name} if gateway else None
