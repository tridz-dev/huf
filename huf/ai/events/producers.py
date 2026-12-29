# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The places events come from. Each function maps one existing signal onto ``emit`` and never raises.

* ``on_delivery_status``: the ``huf_gateway_delivery_status`` hook -> ``message.status_changed``
* ``on_template_status``: the ``huf_template_status_changed`` hook -> ``whatsapp_template.status_changed``, and finishes the
  operation a config apply submitted for that template
* ``on_flow_event``: the flow engine's realtime publisher -> ``flow_run.*`` (stamped with the flow's config bundle, and the
  gateway when the run came from or descends from one)
* ``on_router_unclear``: a ``router.llm`` step that took its default path -> ``flow_run.not_understood``
* ``handoff_started`` / ``handoff_returned``: the conversation handoff and return
* ``config_applied``, ``operation_submitted``: the config engine
"""

from __future__ import annotations

import hashlib
import json

import frappe

from huf.ai.events import run_output, send_trace
from huf.ai.events.emit import DOCTYPE, emit

_FLOW_EVENT_TYPES = {
	"flow_node_start": "flow_run.step_entered",
	"flow_paused": "flow_run.waiting",
	"flow_completed": "flow_run.completed",
	"flow_failed": "flow_run.failed",
	"flow_error": "flow_run.failed",
}
_TEMPLATE_BAD = {"REJECTED", "DISABLED", "PAUSED", "FLAGGED"}


def on_delivery_status(gateway=None, provider_message_id=None, status=None, error_code=None, **_) -> None:
	if not provider_message_id or not status:
		return
	data = {"status": str(status)[:40]}
	if error_code:
		data["error_code"] = str(error_code)[:80]
	sent_by = send_trace.recall(gateway, provider_message_id)  # a flow step's send: name its run and node
	if sent_by.get("node"):
		data["node_id"] = sent_by["node"]
	emit(
		"message.status_changed", "message", provider_message_id, data=data, gateway=gateway,
		flow=sent_by.get("flow"), run_id=sent_by.get("run"), transition_key=str(status).lower(),
	)


def on_template_status(template=None, event=None, payload=None, **_) -> None:
	if not template:
		return
	payload = payload or {}
	data = {
		"event": event, "name": payload.get("message_template_name"), "language": payload.get("message_template_language"),
		"status": payload.get("status") or payload.get("event"), "reason": str(payload.get("reason") or "")[:200] or None,
		"quality": payload.get("new_quality_score"), "category": payload.get("new_category"),
	}
	data = {k: v for k, v in data.items() if v not in (None, "")}
	transition = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]
	emitted = emit("whatsapp_template.status_changed", "whatsapp_template", template, data=data, transition_key=transition)
	if emitted:
		_finish_operation(template, str(data.get("status") or event or "").upper(), data)


def _finish_operation(template: str, status: str, data: dict) -> None:
	"""A template submitted by a config apply has an ``operation_id``; the review result completes or fails it."""
	if status not in ("APPROVED", *_TEMPLATE_BAD):
		return
	row = frappe.db.get_value(
		DOCTYPE, {"event_type": "operation.submitted", "subject_kind": "WhatsAppTemplate", "subject_name": template},
		["operation_id", "bundle"], as_dict=True, order_by="name desc",
	)
	if not row or not row.operation_id:
		return
	ok = status == "APPROVED"
	emit(
		"operation.completed" if ok else "operation.failed", "WhatsAppTemplate", template,
		data={"status": status, **({} if ok else {"reason": data.get("reason")})}, bundle=row.bundle,
		operation_id=row.operation_id, transition_key=f"{row.operation_id}:{status}",
	)


def _payload_of(flow_run) -> dict:
	payload = flow_run.get("trigger_payload")
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except ValueError:
			payload = None
	return payload if isinstance(payload, dict) else {}


def _run_gateway(flow_run) -> str | None:
	"""The gateway a run came from: its trigger payload names it (a chat trigger), else its Gateway Event does, else the
	gateway the run descends from (``_trigger.origin``: a record written by a chat-started run, Q-54)."""
	from huf.ai.flow.engine_parts.lineage import origin_gateway

	payload = _payload_of(flow_run)
	if payload.get("gateway"):
		return str(payload["gateway"])
	if flow_run.get("gateway_event"):
		return frappe.db.get_value("Gateway Event", flow_run.gateway_event, "gateway")
	return origin_gateway(payload)


def _flow_bundle(flow_id: str | None) -> str | None:
	"""The config bundle that manages the Flow Definition (Q-68), so an app can follow its own runs, whatever started
	them (a record, a timed wait, a schedule). None for a flow no bundle manages."""
	if not flow_id:
		return None
	return frappe.db.get_value("Huf Config Resource", {"doctype_name": "Flow Definition", "docname": flow_id}, "bundle") or None


def _run_refs(flow_run) -> dict:
	"""Ids that tie a run to its customer's conversation (never the sender or a message): ``gateway_event`` and ``conversation``."""
	event = flow_run.get("gateway_event") or _payload_of(flow_run).get("gateway_event")  # a chat run names it in its trigger payload
	if not event:
		return {}
	refs = {"gateway_event": str(event)}
	conversation = frappe.db.get_value("Gateway Event", event, "channel_conversation")
	if conversation:
		refs["conversation"] = str(conversation)
	return refs


def on_router_unclear(flow_run, node_id: str | None, reason: str, default: str | None = None) -> None:
	"""A ``router.llm`` step could not pick a path and took its default: ``flow_run.not_understood`` (ids and a reason code only)."""
	data = {"flow": flow_run.get("flow_id"), "node_id": node_id, "reason": reason, "default": default, **_run_refs(flow_run)}
	emit(
		"flow_run.not_understood", "flow_run", flow_run.name, data={k: v for k, v in data.items() if v is not None},
		gateway=_run_gateway(flow_run), flow=flow_run.get("flow_id"), bundle=_flow_bundle(flow_run.get("flow_id")),
		run_id=flow_run.name,
	)


def on_flow_event(flow_run, event_type: str, data: dict | None = None) -> None:
	name = _FLOW_EVENT_TYPES.get(event_type)
	if not name:
		return
	gateway = _run_gateway(flow_run)
	data = data or {}
	body = {"flow": flow_run.get("flow_id"), "status": data.get("status") or flow_run.get("status"), **_run_refs(flow_run)}
	if data.get("node_id"):
		body["node_id"] = data["node_id"]
		body["node_type"] = data.get("node_type")
	if data.get("error"):
		body["error"] = str(data["error"])[:300]
	if event_type == "flow_completed" and (output := run_output.of_run(flow_run, data.get("node_id"))):
		body["output"] = output  # opt-in: only the keys the site allows (events/run_output.py)
	emit(
		name, "flow_run", flow_run.name, data={k: v for k, v in body.items() if v is not None}, gateway=gateway,
		flow=flow_run.get("flow_id"), bundle=_flow_bundle(flow_run.get("flow_id")), run_id=flow_run.name,
	)


def handoff_started(conversation, target: str | None = None) -> None:
	emit(
		"conversation.handoff_started", "conversation", conversation.name, gateway=conversation.gateway,
		data={"target": target, "handoff_doctype": conversation.get("handoff_doctype"), "handoff_name": conversation.get("handoff_name")},
	)


def handoff_returned(conversation) -> None:
	emit("conversation.handoff_returned", "conversation", conversation.name, gateway=conversation.gateway)


def config_applied(bundle: str | None, revision: int, summary: dict, source_ref: str | None = None, plan_id: str | None = None) -> None:
	emit(
		"config.applied", "bundle", bundle or "", bundle=bundle,
		data={"revision": revision, "summary": summary, "source_ref": source_ref, "plan_id": plan_id},
		transition_key=f"{bundle}:{revision}",
	)


def operation_submitted(kind: str, name: str, operation_id: str, bundle: str | None = None) -> None:
	emit("operation.submitted", kind, name, bundle=bundle, operation_id=operation_id, data={"operation_id": operation_id}, transition_key=operation_id)
