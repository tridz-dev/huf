# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Read the outbox: a cursor-paged list and a tail for the stream.

The cursor is the event id. Ids are assigned at insert and increase; a transaction that commits late can appear after a
higher id, so the feed guarantees order of ids, not gapless delivery (``huf_events_settle_seconds`` hides the newest rows for
that long when a consumer needs to be safe against it). Events the viewer may not see are skipped, and the cursor moves
past them.
"""

from __future__ import annotations

import json

import frappe

from huf.ai.events.access import Viewer
from huf.ai.events.emit import DOCTYPE
from huf.ai.events.types import EVENT_TYPES

MAX_LIMIT = 200
_SCAN_PAGES = 5
MAX_SOURCES = 50  # gateways, bundles or flows one feed/stream request may follow
MIN_FLOW_PREFIX = 3
_FIELDS = [
	"name", "event_type", "occurred_at", "subject_kind", "subject_name", "gateway", "flow", "bundle", "actor",
	"run_id", "operation_id", "data",
]


def _utc(value) -> str | None:
	"""A naive site-local datetime as ISO 8601 UTC (``Z``): Frappe stores times without an offset, in the site's zone."""
	if not value:
		return None
	from datetime import UTC
	from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

	moment = frappe.utils.get_datetime(value)
	if moment.tzinfo is None:
		try:
			moment = moment.replace(tzinfo=ZoneInfo(frappe.utils.get_system_timezone()))
		except ZoneInfoNotFoundError:
			moment = moment.replace(tzinfo=UTC)
	return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def shape(row) -> dict:
	data = row.get("data")
	try:
		data = json.loads(data) if isinstance(data, str) and data else (data or {})
	except ValueError:
		data = {}
	# ids that tie the event to a customer's conversation sit under ``correlation``, not in the payload
	refs = {k: data.pop(k) for k in ("conversation", "gateway_event") if isinstance(data, dict) and k in data}
	return {
		"id": str(row["name"]),
		"type": row["event_type"],
		"occurred_at": str(row["occurred_at"]) if row.get("occurred_at") else None,
		"occurred_at_utc": _utc(row.get("occurred_at")),
		"subject": {"kind": row.get("subject_kind"), "name": row.get("subject_name")},
		"bundle": row.get("bundle"),
		"gateway": row.get("gateway"),
		"flow": row.get("flow"),
		"correlation": {"run_id": row.get("run_id"), "operation_id": row.get("operation_id"), **refs},
		"data": data,
	}


def parse_types(raw) -> list[str] | None:
	if not raw:
		return None
	names = [t.strip() for t in (raw if isinstance(raw, list) else str(raw).split(",")) if t and t.strip()]
	unknown = [t for t in names if t not in EVENT_TYPES and not t.endswith(".*")]
	if unknown:
		from huf.api.v1.errors import ValidationError

		raise ValidationError(f"Unknown event type: {', '.join(unknown)}. See GET /events/types for the catalogue.")
	return names or None


def _filters(after: int, types, bundle, gateway) -> list:
	filters: list = [["name", ">", after]]
	if types and not any(t.endswith(".*") for t in types):
		filters.append(["event_type", "in", types])  # a wildcard is matched in Python, after the read
	for field, value in (("bundle", bundle), ("gateway", gateway)):
		names = parse_names(value, field)
		if names:
			filters.append([field, "in", names] if len(names) > 1 else [field, "=", names[0]])
	return filters


def parse_flows(raw) -> tuple[list[str], list[str]]:
	"""``flow=`` -> ``(exact names, prefixes)``: ``a,b`` names flows, ``wf.shop.*`` every flow whose name starts with
	``wf.shop.`` (Q-68: one app's runs). A prefix needs at least MIN_FLOW_PREFIX characters before the ``*``."""
	exact, prefixes = [], []
	for name in parse_names(raw, "flow"):
		if not name.endswith("*"):
			exact.append(name)
			continue
		stem = name[:-1]
		if len(stem) < MIN_FLOW_PREFIX or "*" in stem:
			from huf.api.v1.errors import ValidationError

			raise ValidationError(f"A flow prefix needs at least {MIN_FLOW_PREFIX} characters before a final '*'.")
		prefixes.append(stem)
	return exact, prefixes


def _flow_or_filters(flows: tuple[list[str], list[str]]) -> list | None:
	exact, prefixes = flows
	if not exact and not prefixes:
		return None
	# ``_`` and ``%`` inside a prefix act as wildcards here, so the SQL may return a little more: ``_matches_flow`` decides
	return ([["flow", "in", exact]] if exact else []) + [["flow", "like", f"{p}%"] for p in prefixes]


def _matches_flow(row, flows: tuple[list[str], list[str]]) -> bool:
	exact, prefixes = flows
	if not exact and not prefixes:
		return True
	flow = row.get("flow") or ""
	return flow in exact or any(flow.startswith(p) for p in prefixes)


def parse_names(raw, field: str = "value") -> list[str]:
	"""``a,b`` (or a list) -> names, so one feed or stream follows many gateways or bundles (at most MAX_SOURCES)."""
	if not raw:
		return []
	names = list(dict.fromkeys(n.strip() for n in (raw if isinstance(raw, list) else str(raw).split(",")) if n and n.strip()))
	if len(names) > MAX_SOURCES:
		from huf.api.v1.errors import ValidationError

		raise ValidationError(f"At most {MAX_SOURCES} values for {field}.")
	return names


def _matches_types(row, types) -> bool:
	if not types:
		return True
	return any(row["event_type"] == t or (t.endswith(".*") and row["event_type"].startswith(t[:-1])) for t in types)


def _settle_filter(filters: list) -> list:
	seconds = int(frappe.conf.get("huf_events_settle_seconds") or 0)
	if seconds > 0:
		filters.append(["creation", "<=", frappe.utils.add_to_date(frappe.utils.now_datetime(), seconds=-seconds)])
	return filters


def fetch(
	viewer: Viewer, after: int = 0, types=None, bundle=None, gateway=None, limit: int = 100, flow=None
) -> tuple[list[dict], int, bool]:
	"""`(events the viewer may see, highest id scanned, more_available)` for ids above `after`."""
	limit = max(1, min(int(limit), MAX_LIMIT))
	flows = flow if isinstance(flow, tuple) else parse_flows(flow)
	items: list[dict] = []
	cursor = after
	for _ in range(_SCAN_PAGES):
		rows = frappe.get_all(
			DOCTYPE, filters=_settle_filter(_filters(cursor, types, bundle, gateway)), or_filters=_flow_or_filters(flows),
			fields=_FIELDS, order_by="name asc", limit=limit,
		)
		for row in rows:
			cursor = int(row["name"])
			if _matches_types(row, types) and _matches_flow(row, flows) and viewer.can_see(row):
				items.append(shape(row))
				if len(items) >= limit:
					return items, cursor, True
		if len(rows) < limit:
			return items, cursor, False
	return items, cursor, True


def get_one(viewer: Viewer, event_id: int) -> dict | None:
	row = frappe.db.get_value(DOCTYPE, event_id, _FIELDS, as_dict=True) if frappe.db.exists(DOCTYPE, event_id) else None
	return shape(row) if row and viewer.can_see(row) else None
