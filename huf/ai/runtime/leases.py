"""Run attempts and leases (T01-PR4).

Every execution of a queued Agent Run is an *attempt* holding a time-bound *lease*
(``lease_owner`` = ``hostname:pid``, ``lease_expires_at``). The drainer renews it from the
existing ``_RunHeartbeat``; recovery treats a Started run whose lease expired as lost and
either re-queues it as ``attempt + 1`` (when the snapshotted retry policy allows and no
external side effect is in an unknown state) or fails it.

Dark by default: nothing here runs unless site config ``huf_run_leases`` is truthy.
All writes are guarded single-statement UPDATEs (same pattern as
``_guarded_start_queued_run``), so concurrent workers/sweepers cannot both win.
"""

from __future__ import annotations

import os
import socket

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

HEARTBEAT_S = 180  # mirrors integration._QUEUE_HEARTBEAT_INTERVAL
LEASE_TTL_S = 3 * HEARTBEAT_S

LEASE_EXHAUSTED = "Worker lost and the run used all of its attempts; it was not retried."
NEEDS_HUMAN = (
	"Worker lost while an external action was in progress; it is unknown whether it ran. "
	"The run was not retried automatically. Check the result and send the request again."
)
LEASE_RECOVERED = "Worker lease expired; run re-queued as attempt {attempt}."


def enabled() -> bool:
	try:
		return bool(int(frappe.conf.get("huf_run_leases") or 0))
	except (TypeError, ValueError):
		return False


def worker_id() -> str:
	return f"{socket.gethostname()}:{os.getpid()}"


def _changed(run_id, check) -> bool:
	n = getattr(getattr(frappe.db, "_cursor", None), "rowcount", None)
	if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
		return n > 0
	return bool(check())


def max_attempts_for(pool) -> int:
	"""Attempts allowed by a pool's failure policy; no pool -> site conf (default 1 = today)."""
	if pool is not None:
		policy = getattr(pool, "failure_policy", "Fail") or "Fail"
		retries = int(getattr(pool, "retry_count", 0) or 0)
		if policy == "Retry N":
			return 1 + max(retries, 0)
		if policy == "Requeue elsewhere":
			return 1 + max(retries, 1)
		return 1
	try:
		return max(1, int(frappe.conf.get("huf_run_max_attempts") or 1))
	except (TypeError, ValueError):
		return 1


def begin_attempt(run_id: str, pool=None, owner: str | None = None, ttl: int = LEASE_TTL_S, now=None):
	"""Start a new attempt on a Queued run: attempt+1, take the lease, snapshot policy.

	The policy snapshot (``max_attempts``, pool, queue, deadline) is written only on the
	first attempt so a policy change mid-run does not affect a retry. Returns the new
	attempt number, or 0 when the run is no longer Queued (someone else owns it).
	"""
	now = now or now_datetime()
	owner = owner or worker_id()
	expires = add_to_date(now, seconds=ttl)
	deadline = None
	if pool is not None and int(getattr(pool, "default_deadline_s", 0) or 0) > 0:
		deadline = add_to_date(now, seconds=int(pool.default_deadline_s))
	frappe.db.sql(
		"""update `tabAgent Run` set
			attempt = coalesce(attempt, 0) + 1,
			lease_owner = %s, lease_expires_at = %s, last_heartbeat_at = %s,
			max_attempts = if(coalesce(max_attempts, 0) > 0, max_attempts, %s),
			runtime_pool = coalesce(runtime_pool, %s),
			queue_name = coalesce(queue_name, %s),
			deadline_at = coalesce(deadline_at, %s)
		where name = %s and status = 'Queued'""",
		(
			owner,
			expires,
			now,
			max_attempts_for(pool),
			getattr(pool, "name", None),
			getattr(pool, "queue", None),
			deadline,
			run_id,
		),
	)
	if not _changed(run_id, lambda: frappe.db.get_value("Agent Run", run_id, "lease_owner") == owner):
		return 0
	frappe.db.commit()
	return int(frappe.db.get_value("Agent Run", run_id, "attempt") or 0)


def renew(run_id: str, owner: str | None = None, ttl: int = LEASE_TTL_S, now=None) -> bool:
	"""Extend the lease only while we still own it and the run is live (no ``modified`` bump)."""
	now = now or now_datetime()
	owner = owner or worker_id()
	frappe.db.sql(
		"""update `tabAgent Run` set lease_expires_at = %s, last_heartbeat_at = %s
		where name = %s and lease_owner = %s and status in ('Queued', 'Started')""",
		(add_to_date(now, seconds=ttl), now, run_id, owner),
	)
	ok = _changed(run_id, lambda: frappe.db.get_value("Agent Run", run_id, "lease_owner") == owner)
	if ok:
		frappe.db.commit()
	return ok


def release(run_id: str, owner: str | None = None) -> bool:
	"""Drop our lease (run finished or failed). The attempt counter is kept for audit."""
	owner = owner or worker_id()
	frappe.db.sql(
		"""update `tabAgent Run` set lease_owner = null, lease_expires_at = null
		where name = %s and lease_owner = %s""",
		(run_id, owner),
	)
	ok = _changed(run_id, lambda: not frappe.db.get_value("Agent Run", run_id, "lease_owner"))
	if ok:
		frappe.db.commit()
	return ok


def lease_live(row, now=None) -> bool:
	"""True when ``row`` (dict/doc with ``lease_expires_at``) holds an unexpired lease."""
	exp = row.get("lease_expires_at") if hasattr(row, "get") else getattr(row, "lease_expires_at", None)
	return bool(exp) and get_datetime(exp) > (now or now_datetime())


def select_expired(now=None, limit: int = 500) -> list[dict]:
	"""Started runs whose lease has expired (only leased runs; unleased ones keep old rules)."""
	return frappe.get_all(
		"Agent Run",
		filters={"status": "Started", "lease_expires_at": ["<", now or now_datetime()]},
		fields=["name", "conversation", "attempt", "max_attempts", "lease_owner"],
		limit_page_length=limit,
	)


def retry_decision(row, has_unsafe_effect: bool) -> tuple[str, str | None]:
	"""``("requeue", None)`` or ``("fail", message)`` for a run whose lease expired."""
	if has_unsafe_effect:
		return "fail", NEEDS_HUMAN
	attempt = int((row.get("attempt") if hasattr(row, "get") else row.attempt) or 0)
	cap = int((row.get("max_attempts") if hasattr(row, "get") else row.max_attempts) or 1)
	if attempt >= max(cap, 1):
		return "fail", LEASE_EXHAUSTED
	return "requeue", None


def requeue_expired(run_id: str, now=None) -> bool:
	"""Guarded Started -> Queued for an expired lease; clears the lease. True if we won."""
	now = now or now_datetime()
	attempt = int(frappe.db.get_value("Agent Run", run_id, "attempt") or 0)
	frappe.db.sql(
		"""update `tabAgent Run` set status = 'Queued', lease_owner = null, lease_expires_at = null,
			error_message = %s, modified = %s
		where name = %s and status = 'Started' and lease_expires_at < %s""",
		(LEASE_RECOVERED.format(attempt=attempt + 1), now, run_id, now),
	)
	ok = _changed(run_id, lambda: frappe.db.get_value("Agent Run", run_id, "status") == "Queued")
	if ok:
		frappe.db.commit()
	return ok


def fail_expired(run_id: str, message: str, now=None) -> bool:
	"""Guarded Started -> Failed for an expired lease. True if we won."""
	now = now or now_datetime()
	frappe.db.sql(
		"""update `tabAgent Run` set status = 'Failed', error_message = %s, end_time = %s,
			lease_owner = null, lease_expires_at = null, modified = %s
		where name = %s and status = 'Started' and lease_expires_at < %s""",
		(message, now, now, run_id, now),
	)
	ok = _changed(run_id, lambda: frappe.db.get_value("Agent Run", run_id, "status") == "Failed")
	if ok:
		frappe.db.commit()
	return ok


def recover_expired(now=None, *, on_requeue=None) -> dict:
	"""Recover every Started run with an expired lease. Returns ``{requeued, failed}`` names.

	Cancelled runs are failed (never re-run). ``on_requeue(conversation)`` wakes a drainer.
	"""
	from huf.ai.run_control import CANCELLED_BY_USER, is_run_cancelled, mark_cancelled_tool_calls
	from huf.ai.runtime.idempotency import has_unsafe_effect

	now = now or now_datetime()
	out = {"requeued": [], "failed": []}
	for row in select_expired(now):
		name = row["name"]
		try:
			if is_run_cancelled(name):
				action, message = "fail", CANCELLED_BY_USER
			else:
				action, message = retry_decision(row, has_unsafe_effect(name))
			if action == "requeue":
				if requeue_expired(name, now):
					out["requeued"].append(name)
					if on_requeue:
						on_requeue(row.get("conversation"))
			elif fail_expired(name, message, now):
				mark_cancelled_tool_calls(name, message=message, checkpoint=False)
				out["failed"].append(name)
		except Exception as exc:  # one bad row must not stop recovery of the rest
			frappe.logger("huf").warning(f"Lease recovery failed for {name}: {exc!s}")
	return out
