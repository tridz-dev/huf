"""Runner protocol: ordered event batches and checkpoints."""

from __future__ import annotations

import hashlib
import json
import time

import frappe

from huf.ai.runtime import runners

from .core import (
	EVENT_TYPE_RE,
	MAX_BATCH_BYTES,
	MAX_EVENTS_PER_BATCH,
	MAX_EVENT_BYTES,
	MAX_REF_LEN,
	MAX_RESULT_BYTES,
	ProtocolError,
	STATE_TTL_S,
	_audit,
	_get_json,
	_k,
	_r,
	_set_json,
	check_lease,
)


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------


def _seq_key(run_id, attempt):
	return _k("seq", run_id, attempt)


def _reset_seq(run_id, attempt):
	try:
		_r().set(_seq_key(run_id, attempt), 0, ex=STATE_TTL_S)
	except Exception:  # noqa: S110
		pass


def _parse(value, what):
	if isinstance(value, str):
		if len(value.encode()) > MAX_RESULT_BYTES:
			raise ProtocolError(f"{what} too large")
		try:
			return json.loads(value)
		except ValueError:
			raise ProtocolError(f"{what} must be JSON") from None
	return value


def validate_events(events) -> list[dict]:
	events = _parse(events, "events")
	if not isinstance(events, list) or not events:
		raise ProtocolError("events must be a non-empty list")
	if len(events) > MAX_EVENTS_PER_BATCH:
		raise ProtocolError("too many events in batch")
	total = 0
	prev = None
	for ev in events:
		if not isinstance(ev, dict):
			raise ProtocolError("event must be an object")
		seq = ev.get("seq")
		if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
			raise ProtocolError("event seq must be a positive integer")
		if prev is not None and seq != prev + 1:
			raise ProtocolError("event seq must be contiguous")
		prev = seq
		if not EVENT_TYPE_RE.match(str(ev.get("type") or "")):
			raise ProtocolError("invalid event type")
		size = len(json.dumps(ev, default=str).encode())
		if size > MAX_EVENT_BYTES:
			raise ProtocolError("event too large")
		total += size
	if total > MAX_BATCH_BYTES:
		raise ProtocolError("event batch too large")
	return events


def post_events(
	ctx: runners.AuthContext, run_id: str, lease_token: str, events, idempotency_key: str
) -> dict:
	row = check_lease(ctx, run_id, lease_token)
	events = validate_events(events)
	if not idempotency_key or len(str(idempotency_key)) > 128:
		raise ProtocolError("idempotency_key required")
	attempt = int(row.attempt)
	done_key = _k("evt", run_id, attempt, hashlib.sha256(str(idempotency_key).encode()).hexdigest()[:32])
	prior = _get_json(done_key)
	if prior is not None:
		return {**prior, "duplicate": True}
	expected = int(_r().get(_seq_key(run_id, attempt)) or 0) + 1
	if events[0]["seq"] != expected:
		raise ProtocolError(f"out of order: expected seq {expected}")
	user = frappe.db.get_value("Agent Conversation", row.conversation, "owner") if row.conversation else None
	for ev in events:
		frappe.publish_realtime(
			event=f"conversation:{row.conversation}",
			message={
				"type": "runner_event",
				"agent_run_id": run_id,
				"conversation_id": row.conversation,
				"attempt": attempt,
				"seq": ev["seq"],
				"event": ev["type"],
				"data": ev.get("data"),
			},
			user=user or row.owner,
		)
	last = events[-1]["seq"]
	_r().set(_seq_key(run_id, attempt), last, ex=STATE_TTL_S)
	out = {"accepted": len(events), "next_seq": last + 1}
	_set_json(done_key, out)
	return {**out, "duplicate": False}


# --------------------------------------------------------------------------
# Checkpoint
# --------------------------------------------------------------------------


def checkpoint(ctx: runners.AuthContext, run_id: str, lease_token: str, state_blob_ref: str) -> dict:
	"""Store an opaque state reference; handed back on the next attempt's claim."""
	row = check_lease(ctx, run_id, lease_token)
	ref = str(state_blob_ref or "")
	if not ref or len(ref) > MAX_REF_LEN:
		raise ProtocolError("state_blob_ref must be 1..1024 chars")
	value = {"attempt": int(row.attempt), "state_blob_ref": ref, "at": int(time.time())}
	_set_json(_k("ckpt", run_id), value)
	_audit("checkpoint", ctx, run_id, attempt=int(row.attempt))
	return {"stored": True, **value}
