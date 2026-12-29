"""Event feed and stream for the Huf public developer API (v1).

`GET /events` pages thin events (message status, template status, flow steps, handoff, config and operations) by cursor:
`?after=<id>&types=a,b&bundle=&gateway=&flow=&limit=` (`flow` takes names or a `prefix*`, Q-68). `GET /events/{event_id}` returns one. `GET /events/stream` is Server-Sent
Events over the same filters: it replays from `Last-Event-ID` (or `?after=`), then tails until `SSE_MAX_TAIL_SECONDS`
pass; a client reconnects with the last id it saw. Tailing holds a web worker, so it needs a slot (`huf.api.v1.sse_slots`):
without one the stream replays and ends with a `retry:` hint. `GET /events/types` lists the catalogue.

Scope `events:read`. Each event is shown only to callers who may read what it is about (`huf.ai.events.access`).
"""

from __future__ import annotations

import json
import time

import frappe

from huf.ai.events import feed
from huf.ai.events.access import Viewer
from huf.ai.events.types import EVENT_TYPES
from huf.api.v1 import sse_slots
from huf.api.v1.context import RequestContext
from huf.api.v1.endpoints.runs_events import parse_after
from huf.api.v1.errors import NotFoundError, ValidationError
from huf.api.v1.scopes import require_scope

SSE_MAX_TAIL_SECONDS = 55
SSE_POLL_SECONDS = 1.0
SSE_KEEPALIVE_SECONDS = 15
_SSE_HEADERS = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}


def _form(key):
	value = frappe.local.form_dict.get(key)
	return value if value not in ("",) else None


def _limit() -> int:
	try:
		return max(1, min(int(_form("limit") or 100), feed.MAX_LIMIT))
	except (TypeError, ValueError):
		raise ValidationError("limit must be an integer.")


def _last_event_id():
	if _form("after") is not None:
		return _form("after")
	try:
		return frappe.request.headers.get("Last-Event-ID") if frappe.request else None
	except Exception:
		return None


def format_sse(event: dict) -> str:
	return f"id: {event['id']}\nevent: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"


def handle_list_events(context: RequestContext) -> dict:
	"""GET /events - events after a cursor, oldest first."""
	require_scope(context, "events:read")
	after = parse_after(_last_event_id())
	items, cursor, more = feed.fetch(
		Viewer(context.user), after, feed.parse_types(_form("types")), _form("bundle"), _form("gateway"), _limit(),
		flow=feed.parse_flows(_form("flow")),
	)
	return {"items": items, "last_event_id": str(cursor) if cursor else None, "has_more": more}


def handle_get_event(context: RequestContext, event_id: str) -> dict:
	"""GET /events/{event_id} - one event (thin events: fetch the object it names for the rest)."""
	require_scope(context, "events:read")
	if not str(event_id).isdigit():
		raise NotFoundError(f"Event '{event_id}' was not found.")
	event = feed.get_one(Viewer(context.user), int(event_id))
	if event is None:
		raise NotFoundError(f"Event '{event_id}' was not found.")
	return event


def handle_event_types(context: RequestContext) -> dict:
	"""GET /events/types - the event types and what each means."""
	require_scope(context, "events:read")
	return {"types": [{"type": name, "description": meta["description"]} for name, meta in EVENT_TYPES.items()]}


def _stream(viewer: Viewer, after: int, types, bundle, gateway, tail_seconds: float | None = None, flow=None):
	deadline = time.monotonic() + (SSE_MAX_TAIL_SECONDS if tail_seconds is None else tail_seconds)
	last_beat = time.monotonic()
	cursor = after
	while True:
		items, cursor, more = feed.fetch(viewer, cursor, types, bundle, gateway, feed.MAX_LIMIT, flow=flow)
		if not frappe.flags.in_test:
			frappe.db.rollback()  # end the read snapshot so the next poll sees new rows
		for event in items:
			yield format_sse(event)
			last_beat = time.monotonic()
		if more:
			continue
		if time.monotonic() >= deadline:
			return
		if time.monotonic() - last_beat >= SSE_KEEPALIVE_SECONDS:
			yield ": keepalive\n\n"
			last_beat = time.monotonic()
		time.sleep(SSE_POLL_SECONDS)


def handle_event_stream(context: RequestContext):
	"""GET /events/stream - Server-Sent Events; resume with Last-Event-ID or ?after=."""
	require_scope(context, "events:read")
	from werkzeug.wrappers import Response

	after = parse_after(_last_event_id())
	viewer = Viewer(context.user)
	types, bundle, gateway = feed.parse_types(_form("types")), _form("bundle"), _form("gateway")
	flow = feed.parse_flows(_form("flow"))
	body = sse_slots.bounded(
		context.user, lambda tail: _stream(viewer, after, types, bundle, gateway, tail, flow), SSE_MAX_TAIL_SECONDS
	)
	return Response(body, mimetype="text/event-stream", headers=dict(_SSE_HEADERS))
