"""In-process trace context: the single propagation API for Huf runs.

A ``contextvar`` holds the current :class:`Span`. ``start_span`` opens a child of it (or a new root),
and always restores the previous value in ``finally``, which matters because RQ workers reuse threads
between jobs. ``frappe.local`` mirrors the value so request-scoped code without the contextvar copy
(e.g. code run from a fresh thread with ``frappe.init``) still sees it.

``to_carrier`` / ``from_carrier`` serialise ids only (never content) for ``frappe.enqueue`` kwargs,
subflow children, agent delegation and runner manifests. Persistence of spans arrives in a later
PR; this module never raises into the caller and is a no-op when ``observability_enabled`` is off.
"""

import contextvars
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from huf.ai.observability.ids import (
	format_traceparent,
	is_valid_span_id,
	is_valid_trace_id,
	new_span_id,
	new_trace_id,
	parse_traceparent,
)

_LOCAL_KEY = "huf_trace_span"
_current: contextvars.ContextVar = contextvars.ContextVar("huf_trace_span", default=None)


@dataclass
class Span:
	trace_id: str | None = None
	span_id: str | None = None
	parent_span_id: str | None = None
	kind: str = ""
	name: str = ""
	attrs: dict = field(default_factory=dict)
	status: str = "ok"
	started_at: float | None = None
	ended_at: float | None = None
	sampled: bool = True

	@property
	def is_recording(self) -> bool:
		return self.span_id is not None

	@property
	def duration_ms(self) -> int | None:
		if self.started_at is None or self.ended_at is None:
			return None
		return int((self.ended_at - self.started_at) * 1000)

	def set_attr(self, key: str, value) -> None:
		if self.is_recording:
			self.attrs[key] = value

	def set_status(self, status: str) -> None:
		if self.is_recording:
			self.status = status

	def ids(self) -> dict:
		"""Values for a row's ``trace_id/span_id/parent_span_id`` fields (empty for a null span)."""
		return {"trace_id": self.trace_id, "span_id": self.span_id, "parent_span_id": self.parent_span_id}


NULL_SPAN = Span()


def is_enabled() -> bool:
	"""Master switch ``Agent Settings.observability_enabled`` (default on). Never raises."""
	try:
		import frappe

		value = frappe.db.get_single_value("Agent Settings", "observability_enabled", cache=True)
	except Exception:  # noqa: BLE001 - settings unavailable means default on
		return True
	return value is None or bool(int(value))


def current() -> Span | None:
	span = _current.get()
	if span is not None:
		return span
	return _local_get()


def current_ids() -> dict:
	span = current()
	return span.ids() if span else NULL_SPAN.ids()


@contextmanager
def start_span(kind: str, name: str = "", attrs: dict | None = None, parent: Span | None = None):
	"""Open a span as a child of ``parent`` (default: current span) or as a new trace root.

	Yields :data:`NULL_SPAN` when observability is disabled. An exception inside the block marks the
	span ``error`` and is re-raised unchanged.
	"""
	if not is_enabled():
		yield NULL_SPAN
		return
	parent = parent if parent is not None else current()
	span = _new_span(kind, name, attrs, parent)
	token, previous_local = _enter(span)
	try:
		yield span
	except BaseException:
		span.status = "error"
		raise
	finally:
		span.ended_at = time.time()
		_exit(token, previous_local)


@contextmanager
def use_carrier(carrier: dict | None):
	"""Adopt a remote parent (from :func:`from_carrier`) as the current context for the block."""
	parent = from_carrier(carrier)
	if parent is None or not is_enabled():
		yield current()
		return
	token, previous_local = _enter(parent)
	try:
		yield parent
	finally:
		_exit(token, previous_local)


def to_carrier(span: Span | None = None) -> dict:
	"""Ids-only dict for queue kwargs/manifests; empty when there is no recording span."""
	span = span if span is not None else current()
	if not span or not span.is_recording:
		return {}
	return {
		"trace_id": span.trace_id,
		"parent_span_id": span.span_id,
		"traceparent": format_traceparent(span.trace_id, span.span_id, span.sampled),
	}


def from_carrier(carrier) -> Span | None:
	"""Rebuild a parent span from a carrier dict or a bare ``traceparent`` string; None if invalid."""
	if isinstance(carrier, str):
		carrier = {"traceparent": carrier}
	if not isinstance(carrier, dict):
		return None
	parsed = parse_traceparent(carrier.get("traceparent"))
	if parsed:
		return Span(
			trace_id=parsed["trace_id"],
			span_id=parsed["parent_span_id"],
			kind="remote",
			sampled=parsed["sampled"],
		)
	trace_id, span_id = carrier.get("trace_id"), carrier.get("parent_span_id")
	if is_valid_trace_id(trace_id) and is_valid_span_id(span_id):
		return Span(trace_id=trace_id, span_id=span_id, kind="remote")
	return None


def _new_span(kind, name, attrs, parent: Span | None) -> Span:
	has_parent = parent is not None and parent.is_recording
	return Span(
		trace_id=parent.trace_id if has_parent else new_trace_id(),
		span_id=new_span_id(),
		parent_span_id=parent.span_id if has_parent else None,
		kind=kind,
		name=name,
		attrs=dict(attrs or {}),
		started_at=time.time(),
		sampled=parent.sampled if has_parent else True,
	)


def _enter(span: Span):
	previous_local = _local_get()
	_local_set(span)
	return _current.set(span), previous_local


def _exit(token, previous_local) -> None:
	_current.reset(token)
	_local_set(previous_local)


def _local_get():
	try:
		import frappe

		return getattr(frappe.local, _LOCAL_KEY, None)
	except Exception:  # noqa: BLE001 - no frappe.local outside a site context
		return None


def _local_set(value) -> None:
	try:
		import frappe

		setattr(frappe.local, _LOCAL_KEY, value)
	except Exception:  # noqa: BLE001, S110 - no frappe.local outside a site context; contextvar still holds it
		pass
