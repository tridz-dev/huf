"""Stamping run rows with trace identity and carrying it across processes (T03-PR2).

Three helpers, all ids-only and none raising into a caller:

* :func:`child_ids` returns the ``trace_id/span_id/parent_span_id`` for a NEW run row: it inherits the
  trace of the current span (or of an explicit parent row) and gets its own span id; with no parent it
  mints a new root trace. Empty when observability is disabled.
* :func:`adopt_row` makes an existing run row the current span for a block, so anything created inside
  (agent runs, tool calls, procedure runs, child flows) parents to it. A flow resumed after a park uses
  this, so the trace is durable: it is read from the row, never from a queue payload.
* :func:`enqueue` is a ``frappe.enqueue`` wrapper that ships the carrier to the worker and adopts it
  there, for jobs whose target creates a run row.
"""

from __future__ import annotations

import frappe

from huf.ai.observability import context
from huf.ai.observability.ids import (
	TRACE_FIELDS,
	is_valid_span_id,
	is_valid_trace_id,
	new_span_id,
	new_trace_id,
)

TRACE_KWARG = "_trace"


def _row_span(doctype: str | None, name: str | None):
	"""A remote-parent span rebuilt from the ids stored on a run row; None if it has none."""
	if not (doctype and name):
		return None
	try:
		row = frappe.db.get_value(doctype, name, list(TRACE_FIELDS), as_dict=True)
	except Exception:  # noqa: BLE001 - unknown doctype/row or missing columns: treat as untraced
		return None
	if not row or not (is_valid_trace_id(row.trace_id) and is_valid_span_id(row.span_id)):
		return None
	return context.Span(trace_id=row.trace_id, span_id=row.span_id, kind="row")


def child_ids(parent_doctype: str | None = None, parent_name: str | None = None) -> dict:
	"""Trace fields for a new run row. Current span wins, then the explicit parent row, else a new root."""
	try:
		if not context.is_enabled():
			return {}
		parent = context.current()
		if not (parent and parent.is_recording):
			parent = _row_span(parent_doctype, parent_name)
		if parent and parent.is_recording:
			return {"trace_id": parent.trace_id, "span_id": new_span_id(), "parent_span_id": parent.span_id}
		return {"trace_id": new_trace_id(), "span_id": new_span_id(), "parent_span_id": None}
	except Exception:  # noqa: BLE001 - observability must never fail a run
		return {}


def adopt_row(doctype: str, name: str | None):
	"""Context manager: the row's own span is the current span inside the block (no-op when untraced)."""
	span = _row_span(doctype, name) if context.is_enabled() else None
	if span is None:
		return context.use_carrier(None)
	return context.use_carrier({"trace_id": span.trace_id, "parent_span_id": span.span_id})


def enqueue(method, *, trace: bool = True, **kwargs):
	"""``frappe.enqueue`` that carries the current span (ids only) to the worker.

	The carrier travels as ``_trace`` to :func:`run_traced`, which adopts it and calls ``method``; with
	no current span, or ``trace=False``, this is exactly ``frappe.enqueue(method, **kwargs)``.
	"""
	carrier = context.to_carrier() if trace else {}
	if not carrier:
		return frappe.enqueue(method, **kwargs)
	return frappe.enqueue(
		"huf.ai.observability.propagation.run_traced", _method=method, **{TRACE_KWARG: carrier}, **kwargs
	)


def run_traced(_method, _trace=None, **kwargs):
	"""Worker side of :func:`enqueue`: adopt the carrier, then call the original target."""
	if isinstance(_method, str):
		_method = frappe.get_attr(_method)
	with context.use_carrier(_trace):
		return _method(**kwargs)


def tool_call_fields(span_kind: str = "tool_call", flow_run: str | None = None, flow_node_id: str | None = None):
	"""Trace + timing fields for a new ``Agent Tool Call`` row (flow link taken from the current flow span)."""
	from frappe.utils import now_datetime

	fields = child_ids("Agent Run", None)
	if not fields:
		return {}
	fields.update({"span_kind": span_kind, "started_at": now_datetime()})
	if flow_run:
		fields["flow_run"] = flow_run
		fields["flow_node_id"] = flow_node_id
	return fields


def finish_tool_call(doc) -> None:
	"""Stamp ``ended_at``/``duration_ms`` on a tool-call doc about to be saved (no-op if untimed)."""
	from frappe.utils import get_datetime, now_datetime

	try:
		if not doc.get("started_at"):
			return
		ended = now_datetime()
		doc.ended_at = ended
		doc.duration_ms = max(0, int((ended - get_datetime(doc.started_at)).total_seconds() * 1000))
	except Exception:  # noqa: BLE001, S110 - telemetry only
		pass
