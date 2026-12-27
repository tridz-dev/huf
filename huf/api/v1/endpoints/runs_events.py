"""Run event replay for the Huf public developer API (v1).

`GET /runs/{id}/events` rebuilds an ordered, stable event log for one run from
its persisted records (the run itself, its messages, tool calls and tool
confirmations), so any client can replay from the start or resume after a
dropped connection with `Last-Event-ID` / `?after=<id>`.

Event ids are 1-based positions in the ordered log; ordering is by timestamp
and then a fixed per-type rank, so replays of an unchanged run are identical.

Stable event types: run.started, message.delta, tool.call, tool.result,
approval.required, run.completed, run.failed.

The response is JSON by default and Server-Sent Events when the caller sends
`Accept: text/event-stream`. The SSE variant replays, then tails until the run
is terminal or `SSE_MAX_TAIL_SECONDS` elapse (clients reconnect with
`Last-Event-ID`).
"""

from __future__ import annotations

import json
import time

import frappe

from huf.api.v1.context import RequestContext
from huf.api.v1.endpoints.runs import _owns_run
from huf.api.v1.errors import NotFoundError, ValidationError
from huf.api.v1.scopes import require_agent_allowed, require_scope

EVENT_TYPES = (
	"run.started",
	"message.delta",
	"tool.call",
	"tool.result",
	"approval.required",
	"run.completed",
	"run.failed",
)

SSE_MAX_TAIL_SECONDS = 55
SSE_POLL_SECONDS = 1.0
SSE_KEEPALIVE_SECONDS = 15
MAX_REPLAY_EVENTS = 5000

# Tie-break within an identical timestamp: started < tool/message < approval < terminal.
_RANK = {
	"run.started": 0,
	"message.delta": 1,
	"tool.call": 2,
	"tool.result": 3,
	"approval.required": 4,
	"run.completed": 5,
	"run.failed": 5,
}

_TERMINAL_STATUSES = ("Success", "Failed")
_SSE_HEADERS = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}


def _ts(value) -> str | None:
	return str(value) if value else None


def _loads(value):
	if isinstance(value, (dict, list)) or value in (None, ""):
		return value or None
	try:
		return json.loads(value)
	except (TypeError, ValueError):
		return value


def build_events(run: dict, messages: list[dict], tool_calls: list[dict], confirmations: list[dict]) -> list[dict]:
	"""Pure: assemble the ordered event log from plain row dicts (no DB access)."""
	raw: list[tuple] = []

	def add(etype: str, ts, data: dict, tiebreak: str = ""):
		raw.append((str(ts or ""), _RANK[etype], tiebreak, etype, data))

	add("run.started", run.get("start_time") or run.get("creation"), {"agent_id": run.get("agent"), "conversation_id": run.get("conversation")})

	for m in messages:
		if (m.get("role") or "").lower() not in ("agent", "assistant"):
			continue
		if not m.get("content"):
			continue
		add("message.delta", m.get("creation"), {"content": m["content"]}, m.get("name") or "")

	for t in tool_calls:
		cid = t.get("call_id") or t.get("name")
		add("tool.call", t.get("creation"), {"call_id": cid, "tool": t.get("tool"), "arguments": _loads(t.get("tool_args"))}, t.get("name") or "")
		if (t.get("status") or "") not in ("", "Queued", "Started", "Pending"):
			add(
				"tool.result",
				t.get("modified") or t.get("creation"),
				{
					"call_id": cid,
					"tool": t.get("tool"),
					"status": (t.get("status") or "").lower(),
					"result": _loads(t.get("tool_result")),
					"error": t.get("error_message") or None,
				},
				t.get("name") or "",
			)

	for c in confirmations:
		if (c.get("state") or "") != "pending":
			continue
		add("approval.required", c.get("creation"), {"approval_id": c.get("name"), "tool": c.get("tool"), "expires_at": _ts(c.get("expires_at"))}, c.get("name") or "")

	status = run.get("status")
	if status == "Success":
		add("run.completed", run.get("end_time") or run.get("modified"), {"output": run.get("response")})
	elif status == "Failed":
		add("run.failed", run.get("end_time") or run.get("modified"), {"error": run.get("error_message"), "code": run.get("error_code")})

	raw.sort(key=lambda r: (r[0], r[1], r[2]))
	return [
		{"id": str(i), "type": etype, "created_at": ts or None, "data": data}
		for i, (ts, _rank, _tb, etype, data) in enumerate(raw, start=1)
	]


def _load_run_events(run_id: str) -> tuple[list[dict], str]:
	run = frappe.db.get_value(
		"Agent Run",
		run_id,
		["name", "agent", "conversation", "status", "response", "error_message", "error_code", "start_time", "end_time", "creation", "modified"],
		as_dict=True,
	)
	if not run:
		return [], ""
	messages = frappe.get_all(
		"Agent Message",
		filters={"agent_run": run_id},
		fields=["name", "role", "content", "creation"],
		order_by="creation asc",
		limit=MAX_REPLAY_EVENTS,
	)
	tool_calls = frappe.get_all(
		"Agent Tool Call",
		filters={"agent_run": run_id},
		fields=["name", "call_id", "tool", "tool_args", "tool_result", "status", "error_message", "creation", "modified"],
		order_by="creation asc",
		limit=MAX_REPLAY_EVENTS,
	)
	confirmations = frappe.get_all(
		"Agent Tool Confirmation",
		filters={"agent_run": run_id},
		fields=["name", "tool", "state", "expires_at", "creation"],
		order_by="creation asc",
		limit=MAX_REPLAY_EVENTS,
	)
	return build_events(run, messages, tool_calls, confirmations), run.status or ""


def parse_after(value) -> int:
	"""`Last-Event-ID` / `after` -> int position (0 = from the start)."""
	if value in (None, ""):
		return 0
	try:
		after = int(str(value).strip())
	except (TypeError, ValueError):
		raise ValidationError("Last-Event-ID / after must be a non-negative integer event id.")
	if after < 0:
		raise ValidationError("Last-Event-ID / after must be a non-negative integer event id.")
	return after


def format_sse(event: dict) -> str:
	body = {"type": event["type"], "created_at": event["created_at"], **event["data"]}
	return f"id: {event['id']}\nevent: {event['type']}\ndata: {json.dumps(body, default=str)}\n\n"


def _wants_sse() -> bool:
	accept = ""
	try:
		accept = frappe.request.headers.get("Accept", "") if frappe.request else ""
	except Exception:
		pass
	return "text/event-stream" in accept


def _last_event_id() -> str | None:
	form = frappe.local.form_dict
	if form.get("after") not in (None, ""):
		return form.get("after")
	try:
		return frappe.request.headers.get("Last-Event-ID") if frappe.request else None
	except Exception:
		return None


def _sse_stream(run_id: str, after: int, tail_seconds: float | None = None):
	deadline = time.monotonic() + (SSE_MAX_TAIL_SECONDS if tail_seconds is None else tail_seconds)
	last_beat = time.monotonic()
	cursor = after
	while True:
		events, status = _load_run_events(run_id)
		if not frappe.flags.in_test:
			frappe.db.rollback()  # end the read snapshot so the tail sees new rows
		for ev in events:
			if int(ev["id"]) > cursor:
				cursor = int(ev["id"])
				yield format_sse(ev)
				last_beat = time.monotonic()
		if status in _TERMINAL_STATUSES or time.monotonic() >= deadline:
			return
		if time.monotonic() - last_beat >= SSE_KEEPALIVE_SECONDS:
			yield ": keepalive\n\n"
			last_beat = time.monotonic()
		time.sleep(SSE_POLL_SECONDS)


def handle_run_events(context: RequestContext, run_id: str):
	"""GET /huf/api/v1/runs/{run_id}/events - replay (and optionally tail) a run's events."""
	require_scope(context, "runs:read")

	if not frappe.db.exists("Agent Run", run_id):
		raise NotFoundError(f"Run '{run_id}' was not found.")
	run_doc = frappe.get_doc("Agent Run", run_id)
	if not _owns_run(run_doc, context.user):
		raise NotFoundError(f"Run '{run_id}' was not found.")
	require_agent_allowed(context, run_doc.agent)

	after = parse_after(_last_event_id())

	if _wants_sse():
		from werkzeug.wrappers import Response

		from huf.api.v1 import sse_slots

		body = sse_slots.bounded(context.user, lambda tail: _sse_stream(run_id, after, tail), SSE_MAX_TAIL_SECONDS)
		return Response(body, mimetype="text/event-stream", headers=dict(_SSE_HEADERS))

	events, status = _load_run_events(run_id)
	items = [e for e in events if int(e["id"]) > after]
	return {
		"run_id": run_id,
		"items": items,
		"last_event_id": items[-1]["id"] if items else (str(after) if after else None),
		"terminal": status in _TERMINAL_STATUSES,
	}
