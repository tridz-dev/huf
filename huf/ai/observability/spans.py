"""Persistence of spans for kinds with no run row (T03-PR3).

``recorded_span`` opens a child span (via ``context.start_span``) and writes one ``Agent Trace Span``
row when the block ends; ``record_span`` writes a span after the fact (LLM rounds, whose timing is
known only once the provider returned). Both are best effort and never raise into the caller.

* attrs are redacted by ``redact.redact_attrs`` before they enter the buffer;
* sampling: error and cancelled spans are always kept, ok spans are kept with probability
  ``Agent Settings.observability_span_sample_rate``;
* rows are buffered per request and flushed with ``frappe.db.bulk_insert`` at every span boundary
  and in ``finally``, so a run that fails later keeps every span completed before the failure.
"""

from __future__ import annotations

import random
from contextlib import contextmanager
from datetime import datetime

import frappe

from huf.ai.observability import context
from huf.ai.observability.ids import new_span_id, new_trace_id
from huf.ai.observability.redact import redact_attrs

DOCTYPE = "Agent Trace Span"
KINDS = ("llm_call", "knowledge_retrieval", "ssh_exec", "docker_exec", "flow_node")
_BUFFER_KEY = "huf_span_buffer"
_FIELDS = (
	"name", "trace_id", "span_id", "parent_span_id", "kind", "span_name", "status", "error_code",
	"started_at", "ended_at", "duration_ms", "agent_run", "flow_run", "flow_node_id", "attrs",
	"creation", "modified", "modified_by", "owner", "docstatus", "idx",
)


def _setting(fieldname: str, default):
	try:
		value = frappe.db.get_single_value("Agent Settings", fieldname, cache=True)
		return default if value is None else value
	except Exception:  # noqa: BLE001
		return default


def should_keep(status: str) -> bool:
	"""Error/cancelled spans always; ok spans per the sample rate."""
	if status != "ok":
		return True
	try:
		rate = float(_setting("observability_span_sample_rate", 1.0))
	except (TypeError, ValueError):
		rate = 1.0
	if rate >= 1:
		return True
	return rate > 0 and random.random() < rate  # noqa: S311 - sampling, not security


def _dt(ts: float | None):
	return datetime.fromtimestamp(ts) if ts else None


def _capture_content() -> bool:
	return bool(int(_setting("otel_capture_content", 0) or 0))


def _buffer() -> list:
	buf = getattr(frappe.local, _BUFFER_KEY, None)
	if buf is None:
		buf = []
		setattr(frappe.local, _BUFFER_KEY, buf)
	return buf


def flush() -> int:
	"""Write buffered spans. Returns rows written; never raises."""
	buf = _buffer()
	if not buf:
		return 0
	rows = list(buf)
	buf.clear()
	try:
		frappe.db.bulk_insert(DOCTYPE, list(_FIELDS), [[r.get(f) for f in _FIELDS] for r in rows], ignore_duplicates=True)
		return len(rows)
	except Exception:  # noqa: BLE001 - observability must never fail a run
		try:
			frappe.log_error(title="Huf span flush failed", message=frappe.get_traceback())
		except Exception:  # noqa: BLE001, S110
			pass
		return 0


def _enqueue_row(span: context.Span, agent_run, flow_run, flow_node_id, error_code) -> bool:
	if not span.is_recording or not should_keep(span.status):
		return False
	import json

	now = frappe.utils.now_datetime()
	_buffer().append(
		{
			"name": frappe.generate_hash(length=10),
			"trace_id": span.trace_id,
			"span_id": span.span_id,
			"parent_span_id": span.parent_span_id,
			"kind": span.kind,
			"span_name": (span.name or "")[:140],
			"status": span.status if span.status in ("ok", "error", "cancelled") else "error",
			"error_code": (error_code or None) and str(error_code)[:140],
			"started_at": _dt(span.started_at),
			"ended_at": _dt(span.ended_at),
			"duration_ms": span.duration_ms,
			"agent_run": agent_run or None,
			"flow_run": flow_run or None,
			"flow_node_id": flow_node_id or None,
			"attrs": json.dumps(redact_attrs(span.attrs, _capture_content()), default=str),
			"creation": now,
			"modified": now,
			"modified_by": frappe.session.user,
			"owner": frappe.session.user,
			"docstatus": 0,
			"idx": 0,
		}
	)
	return True


@contextmanager
def recorded_span(kind: str, name: str = "", attrs: dict | None = None, *, agent_run=None, flow_run=None,
	flow_node_id=None):
	"""Child span of the current context, persisted when the block ends (also on exception)."""
	with context.start_span(kind, name, attrs) as span:
		try:
			yield span
		finally:
			# start_span stamps ended_at/status after this block; set them here so the row is complete.
			import time

			span.ended_at = time.time()
			try:
				if _exc_active():
					span.status = "error"
				_enqueue_row(span, agent_run, flow_run, flow_node_id, span.attrs.get("error_code"))
				flush()
			except Exception:  # noqa: BLE001, S110
				pass


def _exc_active() -> bool:
	import sys

	return sys.exc_info()[0] is not None


def record_span(kind: str, name: str, started_at: float, ended_at: float, *, status: str = "ok",
	attrs: dict | None = None, agent_run=None, flow_run=None, flow_node_id=None, error_code=None,
	parent: context.Span | None = None) -> str | None:
	"""Persist an already-finished span as a child of ``parent`` (default: current). Returns span_id."""
	try:
		if not context.is_enabled():
			return None
		parent = parent if parent is not None else context.current()
		has_parent = parent is not None and parent.is_recording
		span = context.Span(
			trace_id=parent.trace_id if has_parent else new_trace_id(),
			span_id=new_span_id(),
			parent_span_id=parent.span_id if has_parent else None,
			kind=kind,
			name=name,
			attrs=dict(attrs or {}),
			status=status,
			started_at=started_at,
			ended_at=ended_at,
		)
		if _enqueue_row(span, agent_run, flow_run, flow_node_id, error_code):
			flush()
			return span.span_id
	except Exception:  # noqa: BLE001, S110
		pass
	return None


def record_llm_round(context_dict, *, model: str, started_at: float, ended_at: float, usage: dict,
	cost: float | None = None, finish_reason: str | None = None, stream: bool = False) -> None:
	"""One ``llm_call`` span for a model round (counts and ids only, never prompt/response text)."""
	run_id = context_dict.get("agent_run_id") if isinstance(context_dict, dict) else None
	record_span(
		"llm_call",
		model or "llm",
		started_at,
		ended_at,
		attrs={
			"model": model,
			"input_tokens": usage.get("input_tokens", 0),
			"output_tokens": usage.get("output_tokens", 0),
			"cached_tokens": usage.get("cache_read_tokens", 0),
			"cache_creation_tokens": usage.get("cache_write_tokens", 0),
			"cost": cost,
			"finish_reason": finish_reason,
			"stream": bool(stream),
		},
		agent_run=run_id,
	)
