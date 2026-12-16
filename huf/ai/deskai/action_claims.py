"""Durable one-time DeskAI action approval storage.

Only a dedicated authenticated confirmation route may call ``claim_approval``.
Provider callbacks and agent tools may create proposals, but cannot issue or
claim human approval. The caller owns the surrounding request transaction and
must keep it open through target revalidation and the eventual write.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import frappe

from huf.ai.deskai.action_policy import ActionBinding, assert_binding_matches, build_binding
from huf.ai.deskai.contracts import ContractError

DOCTYPE = "Huf DeskAI Action Approval"


def issue_approval(action: Any, *, policy_generation: int, ttl_seconds: int = 300) -> str:
	"""Persist a proposal and return an opaque id for an on-screen confirmation.

	Identity and site are always read from the current Frappe request. This
	function does not record a human decision.
	"""
	if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 3600:
		raise ContractError("ttl_seconds must be between 1 and 3600")
	binding = build_binding(
		action,
		actor=_identity(),
		site=_site(),
		policy_generation=policy_generation,
		expires_at=int(time.time()) + ttl_seconds,
	)
	opaque_id = secrets.token_urlsafe(32)
	request_key = _request_key(binding)
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"name": opaque_id,
			"request_key": request_key,
			"actor": binding.actor,
			"site": binding.site,
			"action_kind": binding.kind,
			"target_doctype": binding.doctype,
			"target_name": binding.docname,
			"context_id": binding.context_id,
			"expected_revision": binding.expected_revision,
			"arguments_hash": binding.arguments_hash,
			"idempotency_key": binding.idempotency_key,
			"policy_generation": binding.policy_generation,
			"expires_at": binding.expires_at,
			"status": "Pending",
		}
	)
	doc.flags.deskai_server_write = True
	doc.insert(ignore_permissions=True, set_name=opaque_id)
	return opaque_id


def claim_approval(
	approval_id: str,
	action: Any,
	*,
	policy_generation: int,
	now: int | None = None,
	expected_expires_at: int | None = None,
) -> ActionBinding:
	"""Atomically consume one pending approval inside the caller's transaction.

	The row lock is intentionally held until the request commits or rolls back;
	callers must recheck permissions, revision and policy immediately before
	committing the action in this same transaction.
	"""
	if not isinstance(approval_id, str) or len(approval_id) < 32:
		raise ContractError("invalid approval id")
	actor, site = _identity(), _site()
	# Frappe supports SELECT ... FOR UPDATE on MariaDB and PostgreSQL.
	row = frappe.db.sql(
		"select name, actor, site, action_kind, target_doctype, target_name, context_id, "
		"expected_revision, arguments_hash, idempotency_key, policy_generation, expires_at, status "
		"from `tabHuf DeskAI Action Approval` where name=%s for update",
		approval_id,
		as_dict=True,
	)
	if not row:
		raise ContractError("approval not found")
	record = row[0]
	timestamp = int(time.time()) if now is None else now
	if expected_expires_at is not None and (
		type(expected_expires_at) is not int or int(record.expires_at or 0) != expected_expires_at
	):
		raise ContractError("approval review has expired; review it again before applying")
	if record.status == "Expired":
		raise ContractError("approval has expired")
	if record.status != "Pending":
		raise ContractError("approval has already been claimed")
	approved = ActionBinding(
		actor=record.actor,
		site=record.site,
		kind=record.action_kind,
		doctype=record.target_doctype,
		docname=record.target_name,
		context_id=record.context_id,
		expected_revision=record.expected_revision,
		arguments_hash=record.arguments_hash,
		idempotency_key=record.idempotency_key,
		policy_generation=int(record.policy_generation),
		expires_at=int(record.expires_at),
	)
	current = build_binding(
		action,
		actor=actor,
		site=site,
		policy_generation=policy_generation,
		expires_at=approved.expires_at,
	)
	assert_binding_matches(approved, current, now=timestamp)
	changed = frappe.db.sql(
		"update `tabHuf DeskAI Action Approval` set status='Claimed' where name=%s and status='Pending'",
		approval_id,
	)
	# Row lock serializes contenders; the conditional update is a second guard.
	if changed is not None and changed == 0:
		raise ContractError("approval has already been claimed")
	return approved


def renew_approval(
	approval_id: str,
	action: Any,
	*,
	policy_generation: int,
	now: int | None = None,
	ttl_seconds: int = 300,
	expected_expires_at: int | None = None,
) -> int:
	"""Renew one expired, unclaimed approval after a fresh deterministic review."""
	if not isinstance(approval_id, str) or len(approval_id) < 32:
		raise ContractError("invalid approval id")
	if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 3600:
		raise ContractError("ttl_seconds must be between 1 and 3600")
	if type(policy_generation) is not int or policy_generation < 0:
		raise ContractError("policy_generation must be a non-negative integer")
	rows = frappe.db.sql(
		"select actor, site, action_kind, target_doctype, target_name, context_id, expected_revision, "
		"arguments_hash, idempotency_key, policy_generation, expires_at, status, renewed_at "
		"from `tabHuf DeskAI Action Approval` where name=%s for update",
		approval_id,
		as_dict=True,
	)
	if not rows:
		raise ContractError("approval not found")
	record = rows[0]
	timestamp = int(time.time()) if now is None else now
	if type(timestamp) is not int or timestamp < 0:
		raise ContractError("now must be a non-negative integer timestamp")
	if expected_expires_at is not None and (
		type(expected_expires_at) is not int
		or (record.expires_at is not None and int(record.expires_at) != expected_expires_at)
	):
		raise ContractError("approval review is stale; review it again")
	if record.status not in {"Pending", "Expired"} or record.renewed_at:
		raise ContractError("approval has already been claimed")
	# Legacy rows without an expiry cannot be safely claimed. A fresh deterministic
	# review can renew them because the action is still bound and unclaimed.
	if record.expires_at is not None and int(record.expires_at) > timestamp:
		raise ContractError("approval has not expired")
	approved = ActionBinding(
		actor=record.actor,
		site=record.site,
		kind=record.action_kind,
		doctype=record.target_doctype,
		docname=record.target_name,
		context_id=record.context_id,
		expected_revision=record.expected_revision,
		arguments_hash=record.arguments_hash,
		idempotency_key=record.idempotency_key,
		policy_generation=int(record.policy_generation),
		expires_at=int(record.expires_at) if record.expires_at is not None else timestamp + 1,
	)
	current = build_binding(
		action,
		actor=_identity(),
		site=_site(),
		policy_generation=policy_generation,
		expires_at=approved.expires_at,
	)
	if (
		approved.actor,
		approved.site,
		approved.kind,
		approved.doctype,
		approved.docname,
		approved.context_id,
		approved.expected_revision,
		approved.arguments_hash,
		approved.idempotency_key,
	) != (
		current.actor,
		current.site,
		current.kind,
		current.doctype,
		current.docname,
		current.context_id,
		current.expected_revision,
		current.arguments_hash,
		current.idempotency_key,
	):
		raise ContractError("approval binding does not match current action")
	expires_at = timestamp + ttl_seconds
	renewed_on = frappe.utils.now()
	frappe.db.sql(
		"update `tabHuf DeskAI Action Approval` set status='Pending', policy_generation=%s, "
		"expires_at=%s, renewed_at=%s, modified=%s "
		"where name=%s and renewed_at is null and status in ('Pending','Expired')",
		(policy_generation, expires_at, renewed_on, renewed_on, approval_id),
	)
	return expires_at


def approval_remaining_seconds(approval_id: str, *, now: int | None = None) -> int:
	"""Return a server-relative lifetime for rendering an approval countdown."""
	rows = frappe.db.sql(
		"select expires_at from `tabHuf DeskAI Action Approval` where name=%s",
		approval_id,
		as_dict=True,
	)
	if not rows:
		raise ContractError("approval not found")
	timestamp = int(time.time()) if now is None else now
	return max(0, int(rows[0].expires_at or 0) - timestamp)


def approval_expires_at(approval_id: str) -> int:
	"""Return the persisted absolute deadline for a newly issued approval."""
	rows = frappe.db.sql(
		"select expires_at from `tabHuf DeskAI Action Approval` where name=%s",
		approval_id,
		as_dict=True,
	)
	if not rows or rows[0].expires_at is None:
		raise ContractError("approval deadline is unavailable; review it again")
	return int(rows[0].expires_at)


@contextmanager
def recorded_outcome(approval_id: str) -> Iterator[None]:
	"""Record Applied with the target write, or Failed in a short follow-up transaction.

	Wrap the target write that follows ``claim_approval``. Success is written in the
	caller's transaction. On error the apply work is rolled back to a savepoint (the
	claim and its row lock survive), the approval is consumed as ``Failed`` with a
	short code (the exception class, never its message), committed, and re-raised.
	"""
	savepoint = "deskai_apply"
	frappe.db.savepoint(savepoint)
	try:
		yield
	except Exception as exc:
		try:
			frappe.db.rollback(save_point=savepoint)
		except Exception:  # noqa: BLE001
			# The caller committed mid-flight (Studio build); the claim is already durable.
			frappe.db.rollback()
		_set_outcome(approval_id, "Failed", "failed_on", type(exc).__name__[:140])
		frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
		raise
	_set_outcome(approval_id, "Applied", "applied_on")


def mark_unverified(approval_id: str, failure_code: str) -> None:
	"""Downgrade a durable Applied approval whose post-commit verification failed.

	The write is committed and live, so the approval never becomes Failed; it is kept
	distinct so operators can find pages that were published but not verified.
	"""
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set status='Applied (unverified)', failure_code=%s where name=%s and status='Applied'",  # noqa: S608
		(failure_code[:140], approval_id),
	)


def save_restore_snapshot(approval_id: str, snapshot: str) -> None:
	"""Keep the previously published blocks on the publish approval, in the caller's transaction."""
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set restore_snapshot=%s where name=%s and status='Claimed'",  # noqa: S608
		(snapshot, approval_id),
	)


UNDONE = "Undone"


def save_undo_snapshot(approval_id: str, snapshot: str) -> None:
	"""Keep the pre-edit draft on an applied approval so the edit can be undone later."""
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set restore_snapshot=%s where name=%s and status='Applied'",  # noqa: S608
		(snapshot, approval_id),
	)


def mark_undone(approval_id: str, from_statuses: tuple[str, ...]) -> None:
	"""Record that an applied change was undone, so it can never be undone twice."""
	marks = ", ".join(["%s"] * len(from_statuses))
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set status=%s where name=%s and status in ({marks})",  # noqa: S608
		(UNDONE, approval_id, *from_statuses),
	)


def load_restore_source(approval_id: str) -> dict[str, Any]:
	"""Read a publish approval and its restore snapshot, locked for the confirming request."""
	if not isinstance(approval_id, str) or len(approval_id) < 32:
		raise ContractError("invalid source approval id")
	rows = frappe.db.sql(
		"select name, actor, site, action_kind, target_doctype, target_name, status, approval_source, "  # noqa: S608
		"restore_snapshot "
		f"from `tab{DOCTYPE}` where name=%s for update",
		approval_id,
		as_dict=True,
	)
	if not rows:
		raise ContractError("source publish approval not found")
	return rows[0]


def expire_pending(now: int | None = None) -> None:
	"""Scheduler sweep: move unclaimed approvals past their expiry out of Pending."""
	timestamp = int(time.time()) if now is None else now
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set status='Expired', modified=%s where status='Pending' and expires_at <= %s",  # noqa: S608
		(frappe.utils.now(), timestamp),
	)


def _set_outcome(approval_id: str, status: str, column: str, failure_code: str | None = None) -> None:
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set status=%s, {column}=%s, failure_code=%s where name=%s and status='Claimed'",  # noqa: S608
		(status, frappe.utils.now(), failure_code, approval_id),
	)


def _identity() -> str:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		raise ContractError("authenticated identity is required")
	return user


def _site() -> str:
	site = getattr(getattr(frappe, "local", None), "site", None)
	if not site:
		raise ContractError("current site is required")
	return site


def _request_key(binding: ActionBinding) -> str:
	value = "\0".join((binding.actor, binding.site, binding.idempotency_key))
	return hashlib.sha256(value.encode()).hexdigest()
