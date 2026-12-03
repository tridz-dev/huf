"""Assemble the unified trace read model (T03-PR4).

One function per concern, all pure over plain row dicts except the fetchers and the permission gate:

* ``fetch_by_trace_id`` / ``fetch_legacy`` load rows of every kind (bounded, explicit columns, no
  content columns such as prompts, tool args/results or state snapshots);
* ``gate`` decides per row whether the caller may read it. Spans, tool calls, procedure runs and
  decision calls inherit access from their ``agent_run`` or ``flow_run`` (one check per distinct
  parent, so no N+1); unreadable rows collapse to ``{kind, redacted: true}`` with no attrs;
* ``build_contract`` turns the nodes into the shared contract (flat list with ``parent_span_id``).

Rows from before tracing have no ``trace_id``: ``fetch_legacy`` walks the ``parent_run``, ``flow_run``
and ``agent_run`` links, bounded in depth and size, and gives each row a synthetic id so old runs render.
"""

from __future__ import annotations

import hashlib
import json

import frappe

SCHEMA_VERSION = 1
MAX_NODES = 5000
MAX_LEGACY_DEPTH = 12

AGENT_RUN = "Agent Run"
FLOW_RUN = "Agent Flow Run"
TOOL_CALL = "Agent Tool Call"
PROCEDURE_RUN = "Agent Procedure Run"
DECISION_CALL = "Decision Call"
SPAN = "Agent Trace Span"

# doctype -> (node kind, columns fetched, start, end)
_SOURCES = {
	FLOW_RUN: (
		"flow_run",
		[
			"name",
			"trace_id",
			"span_id",
			"parent_span_id",
			"status",
			"flow_id",
			"flow_definition",
			"parent_run",
			"parent_node",
			"started_at",
			"completed_at",
			"owner",
		],
		"started_at",
		"completed_at",
	),
	AGENT_RUN: (
		"agent_run",
		[
			"name",
			"trace_id",
			"span_id",
			"parent_span_id",
			"status",
			"agent",
			"model",
			"provider",
			"parent_run",
			"flow_run",
			"flow_node_id",
			"start_time",
			"end_time",
			"input_tokens",
			"output_tokens",
			"total_tokens",
			"cost",
			"owner",
		],
		"start_time",
		"end_time",
	),
	TOOL_CALL: (
		"tool_call",
		[
			"name",
			"trace_id",
			"span_id",
			"parent_span_id",
			"status",
			"tool",
			"is_mcp_tool",
			"mcp_server",
			"span_kind",
			"agent_run",
			"flow_run",
			"flow_node_id",
			"started_at",
			"ended_at",
			"duration_ms",
			"creation",
			"owner",
		],
		"started_at",
		"ended_at",
	),
	PROCEDURE_RUN: (
		"procedure_run",
		[
			"name",
			"trace_id",
			"span_id",
			"parent_span_id",
			"status",
			"procedure",
			"agent_run",
			"started_at",
			"completed_at",
			"creation",
			"owner",
		],
		"started_at",
		"completed_at",
	),
	DECISION_CALL: (
		"decision_call",
		[
			"name",
			"trace_id",
			"span_id",
			"parent_span_id",
			"status",
			"agent",
			"agent_run",
			"flow_run",
			"flow_node_id",
			"decision_model",
			"started_at",
			"ended_at",
			"latency_ms",
			"input_tokens",
			"output_tokens",
			"cost",
			"creation",
			"owner",
		],
		"started_at",
		"ended_at",
	),
	SPAN: (
		"span",
		[
			"name",
			"trace_id",
			"span_id",
			"parent_span_id",
			"kind",
			"span_name",
			"status",
			"error_code",
			"started_at",
			"ended_at",
			"duration_ms",
			"agent_run",
			"flow_run",
			"flow_node_id",
			"attrs",
			"creation",
		],
		"started_at",
		"ended_at",
	),
}
_ATTR_FIELDS = {
	FLOW_RUN: ("flow_id", "parent_node"),
	AGENT_RUN: (
		"agent",
		"model",
		"provider",
		"input_tokens",
		"output_tokens",
		"total_tokens",
		"cost",
		"flow_node_id",
	),
	TOOL_CALL: ("tool", "is_mcp_tool", "mcp_server", "span_kind", "flow_node_id", "duration_ms"),
	PROCEDURE_RUN: ("procedure",),
	DECISION_CALL: (
		"agent",
		"decision_model",
		"latency_ms",
		"input_tokens",
		"output_tokens",
		"cost",
		"flow_node_id",
	),
	SPAN: ("error_code", "flow_node_id"),
}
_NAME_FIELD = {
	FLOW_RUN: "flow_id",
	AGENT_RUN: "agent",
	TOOL_CALL: "tool",
	PROCEDURE_RUN: "procedure",
	DECISION_CALL: "decision_model",
	SPAN: "span_name",
}


def _iso(value):
	return value.isoformat() if hasattr(value, "isoformat") else (str(value) if value else None)


def _ms_between(start, end):
	try:
		return int((end - start).total_seconds() * 1000) if start and end else None
	except Exception:  # noqa: BLE001
		return None


def _legacy_id(doctype: str, name: str) -> str:
	return "legacy-" + hashlib.sha1(f"{doctype}:{name}".encode()).hexdigest()[:16]  # noqa: S324 - opaque id


def _fetch(doctype: str, filters: dict, limit: int) -> list[dict]:
	cols = _SOURCES[doctype][1]
	cols = [c for c in cols if frappe.db.has_column(doctype, c)] if doctype == SPAN else cols
	return frappe.get_all(
		doctype,
		filters=filters,
		fields=cols,
		order_by=f"{_SOURCES[doctype][2]} asc",
		limit=limit,
		ignore_permissions=True,
	)


def fetch_by_trace_id(trace_id: str, cap: int | None = None) -> list[tuple[str, dict]]:
	"""Rows of every kind sharing ``trace_id`` (cap+1 per kind so truncation is detectable)."""
	cap = cap or MAX_NODES
	out = []
	for doctype in _SOURCES:
		for row in _fetch(doctype, {"trace_id": trace_id}, cap + 1):
			out.append((doctype, row))
	return out


def fetch_legacy(doctype: str, name: str, cap: int | None = None) -> list[tuple[str, dict]]:
	"""Walk links from a run without trace_id: up to the root, then down through every child kind."""
	cap = cap or MAX_NODES
	seen: dict[tuple[str, str], dict] = {}

	def load(dt, nm):
		if (dt, nm) in seen or len(seen) > cap:
			return None
		rows = _fetch(dt, {"name": nm}, 1)
		if rows:
			seen[(dt, nm)] = rows[0]
		return rows[0] if rows else None

	# up
	current = load(doctype, name)
	for _ in range(MAX_LEGACY_DEPTH):
		if not current:
			break
		parent = None
		if current.get("parent_run"):
			dt = FLOW_RUN if (FLOW_RUN, current["name"]) in seen else AGENT_RUN
			parent = load(dt, current["parent_run"])
		elif seen.get((AGENT_RUN, current["name"])) is current and current.get("flow_run"):
			parent = load(FLOW_RUN, current["flow_run"])
		current = parent
	# down (breadth first, bounded)
	for _ in range(MAX_LEGACY_DEPTH):
		agent_ids = [n for (dt, n) in seen if dt == AGENT_RUN]
		flow_ids = [n for (dt, n) in seen if dt == FLOW_RUN]
		before = len(seen)
		queries = []
		if flow_ids:
			queries += [
				(FLOW_RUN, {"parent_run": ["in", flow_ids]}),
				(AGENT_RUN, {"flow_run": ["in", flow_ids]}),
				(DECISION_CALL, {"flow_run": ["in", flow_ids]}),
				(TOOL_CALL, {"flow_run": ["in", flow_ids]}),
			]
		if agent_ids:
			queries += [
				(AGENT_RUN, {"parent_run": ["in", agent_ids]}),
				(TOOL_CALL, {"agent_run": ["in", agent_ids]}),
				(PROCEDURE_RUN, {"agent_run": ["in", agent_ids]}),
				(DECISION_CALL, {"agent_run": ["in", agent_ids]}),
			]
		for dt, filters in queries:
			for row in _fetch(dt, filters, cap + 1 - len(seen)):
				if len(seen) > cap:
					break
				seen.setdefault((dt, row["name"]), row)
		if len(seen) == before or len(seen) > cap:
			break
	return [(dt, row) for (dt, _), row in seen.items()]


def _parent_ref(doctype: str, row: dict) -> tuple[str, str] | None:
	"""Legacy parent link of a row as (doctype, name)."""
	if doctype == FLOW_RUN:
		return (FLOW_RUN, row["parent_run"]) if row.get("parent_run") else None
	if doctype == AGENT_RUN:
		if row.get("parent_run"):
			return (AGENT_RUN, row["parent_run"])
		return (FLOW_RUN, row["flow_run"]) if row.get("flow_run") else None
	if row.get("agent_run"):
		return (AGENT_RUN, row["agent_run"])
	if row.get("flow_run"):
		return (FLOW_RUN, row["flow_run"])
	return None


class Gate:
	"""Per-request read-permission decisions, cached per distinct run."""

	def __init__(self):
		self._cache: dict[tuple[str, str], bool] = {}

	def can_read(self, doctype: str, row: dict) -> bool:
		if doctype == FLOW_RUN:
			return self._check(FLOW_RUN, row["name"])
		if doctype == AGENT_RUN:
			return self._check(AGENT_RUN, row["name"])
		if row.get("agent_run"):
			return self._check(AGENT_RUN, row["agent_run"])
		if row.get("flow_run"):
			return self._check(FLOW_RUN, row["flow_run"])
		return self._check(doctype, row["name"])

	def _check(self, doctype: str, name: str) -> bool:
		key = (doctype, name)
		if key not in self._cache:
			try:
				if doctype == FLOW_RUN:
					from huf.ai.flow.runs.access import can_access_run

					ok = can_access_run(name, "read")
				else:
					ok = bool(frappe.has_permission(doctype, "read", doc=name))
			except Exception:  # noqa: BLE001 - deny on any failure
				ok = False
			self._cache[key] = ok
		return self._cache[key]


def _attrs(doctype: str, row: dict) -> dict:
	attrs = {k: row.get(k) for k in _ATTR_FIELDS[doctype] if row.get(k) not in (None, "")}
	if doctype == SPAN and row.get("attrs"):
		try:
			parsed = json.loads(row["attrs"]) if isinstance(row["attrs"], str) else row["attrs"]
			if isinstance(parsed, dict):
				attrs = {**parsed, **attrs}
		except ValueError:
			pass
	return attrs


def _node(doctype: str, row: dict, readable: bool, legacy: bool) -> dict:
	kind, _cols, start_f, end_f = _SOURCES[doctype]
	if doctype == SPAN:
		kind = row.get("kind") or "span"
	elif doctype == TOOL_CALL and row.get("span_kind"):
		kind = row["span_kind"]
	node_id = _legacy_id(doctype, row["name"]) if legacy or not row.get("span_id") else row["span_id"]
	node = {"id": node_id, "kind": kind, "parent_span_id": None if legacy else row.get("parent_span_id")}
	if not readable:
		node["redacted"] = True
		return node
	started, ended = row.get(start_f), row.get(end_f)
	node.update(
		{
			"name": row.get(_NAME_FIELD[doctype]) or doctype,
			"status": row.get("status"),
			"started_at": _iso(started),
			"ended_at": _iso(ended),
			"duration_ms": row.get("duration_ms") or row.get("latency_ms") or _ms_between(started, ended),
			"ref": {"doctype": doctype, "name": row["name"]},
			"attrs": _attrs(doctype, row),
			"redacted": False,
		}
	)
	return node


def _sort_key(item):
	doctype, row = item
	value = row.get(_SOURCES[doctype][2]) or row.get("creation")
	return (str(value) if value else "", row["name"])


def build_contract(
	items: list[tuple[str, dict]],
	*,
	legacy: bool,
	trace_id: str | None,
	gate: Gate | None = None,
	cap: int | None = None,
	offset: int = 0,
	limit: int | None = None,
	focus: tuple[str, str] | None = None,
) -> dict:
	"""Shared contract: ``{schema_version, trace_id, legacy, truncated, total, root_id, focus_id, spans}``.

	``spans`` is a flat list ordered by start time; each node names its ``parent_span_id``. ``offset``/``limit``
	paginate that list (the node cap applies first and sets ``truncated``).
	"""
	cap = cap or MAX_NODES
	gate = gate or Gate()
	items = sorted(items, key=_sort_key)
	truncated = len(items) > cap
	items = items[:cap]
	ids = {}
	for doctype, row in items:
		ids[(doctype, row["name"])] = (
			_legacy_id(doctype, row["name"]) if legacy or not row.get("span_id") else row["span_id"]
		)
	nodes = []
	for doctype, row in items:
		node = _node(doctype, row, gate.can_read(doctype, row), legacy)
		if legacy:
			ref = _parent_ref(doctype, row)
			node["parent_span_id"] = ids.get(ref) if ref else None
		nodes.append(node)
	present = {n["id"] for n in nodes}
	roots = [n for n in nodes if not n["parent_span_id"] or n["parent_span_id"] not in present]
	page = nodes[offset:] if limit is None else nodes[offset : offset + max(limit, 0)]
	if not trace_id:
		trace_id = next((r.get("trace_id") for _, r in items if r.get("trace_id")), None)
	return {
		"schema_version": SCHEMA_VERSION,
		"trace_id": trace_id,
		"legacy": legacy,
		"truncated": truncated,
		"total": len(nodes),
		"root_id": roots[0]["id"] if roots else None,
		"focus_id": ids.get(focus) if focus else None,
		"spans": page,
	}
