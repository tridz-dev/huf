"""Pending-approval hold for parked code executions (re-exported by ``code_execution``)."""

from __future__ import annotations

import json

import frappe


def _ce():
	"""Late lookup so patches on ``code_execution`` names stay effective."""
	from huf.ai.tools import code_execution

	return code_execution


# ---------------------------------------------------------------------------
# E2b — Pending-approval hold (Phase 5)
#
# An ``Ask Every Time`` dispatch parks the call behind an
# ``Agent Execution Approval`` record instead of enqueueing. The raw ``code``
# and the ``acting_user`` are deliberately NOT persisted on any DocType (the
# audit rows carry only ``code_ref``), so the resumable dispatch payload is
# held in Redis for exactly as long as the approval stays actionable
# (``expires_on`` == now + ``_APPROVAL_TTL_HOURS``; the hold TTL matches).
# ``approve_execution()`` resolves the hold and enqueues; a missing hold at
# approval time means the window lapsed (Redis TTL / eviction / restart) and
# the approval is treated as Expired. The hold is the ONLY source of the raw
# code and the original requester — a lost hold can never be substituted with
# the approver's identity or a re-supplied payload (fail closed).
# ---------------------------------------------------------------------------

#: Redis key prefix for parked (pending-approval) execution payloads.
_PENDING_EXECUTION_PREFIX = "huf_pending_execution"


class PendingExecutionExpired(Exception):
	"""The Redis hold for a parked execution lapsed before it was approved."""


def _pending_execution_key(approval_name: str) -> str:
	return f"{_PENDING_EXECUTION_PREFIX}:{approval_name}"


def stash_pending_execution(
	approval_name: str,
	*,
	code: str,
	profile_snapshot: dict,
	acting_user: str | None,
	inputs: dict | None = None,
	flow_ref: dict | None = None,
	ttl_hours: int | None = None,
) -> None:
	"""Hold the resumable dispatch payload for a parked execution in Redis.

	Called by :func:`_dispatch` right after the ``Agent Execution Approval``
	row is inserted. The TTL mirrors the approval's ``expires_on`` so the hold
	never outlives the window in which the approval is actionable. The payload
	is the only place the raw code survives between park and approval; nothing
	is written to the database.
	"""
	payload = {
		"code": code,
		"code_ref": _ce()._sha256(code),
		"profile_snapshot": profile_snapshot or {},
		"acting_user": acting_user,
		"inputs": inputs,
		"flow_ref": flow_ref,
	}
	frappe.cache().set_value(
		_pending_execution_key(approval_name),
		json.dumps(payload, default=str),
		expires_in_sec=(ttl_hours or _ce()._APPROVAL_TTL_HOURS) * 3600,
	)


def load_pending_execution(approval_doc) -> dict:
	"""Load and validate the parked payload for an ``Agent Execution Approval``.

	Returns ``{"code", "profile_snapshot", "acting_user"}`` ready for
	:func:`enqueue_execution`. Fails closed at every step:
	  - missing/corrupt hold → :class:`PendingExecutionExpired` (the caller
	    lapses the approval to Expired);
	  - held code that no longer hashes to the approval's ``code_ref`` →
	    ``frappe.ValidationError`` (nothing is enqueued);
	  - missing/unresolvable ``acting_user`` → ``frappe.ValidationError``
	    (the approver's identity is NEVER substituted).
	"""
	raw = frappe.cache().get_value(_pending_execution_key(approval_doc.name))
	payload = None
	if raw:
		try:
			payload = json.loads(raw)
		except (TypeError, ValueError):
			payload = None
	if not isinstance(payload, dict):
		frappe.log_error(
			title="Huf Code Execution Approval",
			message=f"pending execution hold for approval {approval_doc.name} is missing or corrupt",
		)
		raise PendingExecutionExpired(approval_doc.name)

	code = payload.get("code")
	if not isinstance(code, str) or not code or _ce()._sha256(code) != (approval_doc.code_ref or ""):
		frappe.log_error(
			title="Huf Code Execution Approval",
			message=f"pending execution hold for approval {approval_doc.name} failed integrity check",
		)
		frappe.throw(
			"The parked execution payload failed its integrity check; refusing to enqueue.",
			frappe.ValidationError,
		)

	acting_user = payload.get("acting_user")
	if not isinstance(acting_user, str) or not acting_user:
		frappe.log_error(
			title="Huf Code Execution Approval",
			message=f"pending execution hold for approval {approval_doc.name} has no acting user",
		)
		frappe.throw(
			"The original requesting user for this execution is no longer resolvable; "
			"refusing to enqueue (the approver's identity is never substituted).",
			frappe.ValidationError,
		)

	snapshot = payload.get("profile_snapshot")
	inputs = payload.get("inputs")
	flow_ref = payload.get("flow_ref")
	return {
		"code": code,
		"profile_snapshot": snapshot if isinstance(snapshot, dict) else {},
		"acting_user": acting_user,
		"inputs": inputs if isinstance(inputs, dict) else None,
		"flow_ref": flow_ref if isinstance(flow_ref, dict) else None,
	}


def clear_pending_execution(approval_name: str) -> None:
	"""Drop the Redis hold for a parked execution (consumed, rejected, lapsed)."""
	frappe.cache().delete_key(_pending_execution_key(approval_name))


def enqueue_approved_execution(approval_doc, payload: dict) -> None:
	"""Enqueue the execution parked behind a just-approved ``approval_doc``.

	Called by ``approve_execution()`` only AFTER the approval row is saved as
	``Approved`` (the worker-side ``_approval_blocks`` safety net refuses to
	run otherwise). ``payload`` must come from :func:`load_pending_execution`
	(already validated); the hold is cleared once the job is enqueued.
	"""
	_ce().enqueue_execution(
		approval_doc.agent_tool_call,
		payload["code"],
		payload["profile_snapshot"],
		acting_user=payload["acting_user"],
		inputs=payload.get("inputs"),
		flow_ref=payload.get("flow_ref"),
	)
	clear_pending_execution(approval_doc.name)
