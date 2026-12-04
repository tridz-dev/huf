# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Rate and concurrency limits for the published-capability gateway.

* ``count_call``: every ``tools/call`` (discover and invoke, refused or not) counts against a
  per-user and a per-credential minute window *before* any capability data is loaded.
* ``enforce_capability_quota``: the per-user hourly quota of one capability
  (``max_calls_per_hour``, default ``DEFAULT_CALLS_PER_HOUR``), counted once a call is valid.
* ``reserve_agent_run`` / ``track_agent_run``: at most ``huf_mcp_max_active_agent_runs_per_user``
  (site config, default ``DEFAULT_MAX_ACTIVE_AGENT_RUNS``) Agent runs started through the gateway
  may be Queued or Started for one user at a time. The check and the reservation happen together
  under a short per-user redis lock, so concurrent calls cannot both take the last slot. A call
  holds a ``pending:`` placeholder from ``reserve_agent_run`` until ``track_agent_run`` swaps in the
  run id, or ``release_agent_run`` drops it (placeholders also expire on their own).

  The slot list lives in the cache. If the cache is flushed or restarted mid-run the key disappears;
  ``reserve_agent_run`` then rebuilds it from the user's Queued/Started Agent Run rows (owner = user,
  created within the slot TTL) instead of treating the user as idle. That recount is conservative: it
  also counts the user's active runs that did not start through the gateway. Reservations that were
  held only in the lost cache entry cannot be recovered and are dropped.
"""

from __future__ import annotations

import contextlib
import json
import time
import uuid

import frappe
from frappe.utils import cint

from huf.ai.external.capabilities import CapabilityError

CALLS_PER_MINUTE = 60
CREDENTIAL_CALLS_PER_MINUTE = 60
DEFAULT_CALLS_PER_HOUR = 600
DEFAULT_MAX_ACTIVE_AGENT_RUNS = 3
ACTIVE_RUN_STATES = ("Queued", "Started")
_ACTIVE_TTL = 24 * 3600
_PENDING_PREFIX = "pending:"
_PENDING_TTL = 30 * 60
_LOCK_TTL = 10
_LOCK_WAIT = 5


def _count(key: str, window: int) -> int:
	full = frappe.cache.make_key(key)
	value = frappe.cache.incr(full)
	if value == 1:
		frappe.cache.expire(full, window)
	return int(value)


def count_call(context) -> None:
	"""Count one gateway tool call; raises ``rate_limited`` over either minute limit."""
	user = getattr(context, "user", None)  # the transport only dispatches authenticated calls
	over_user = bool(user) and _count(f"huf:mcp-cap:rpm:{user}", 60) > CALLS_PER_MINUTE
	credential = getattr(context, "credential_id", None)
	over_cred = (
		bool(credential) and _count(f"huf:mcp-cap:rpm-cred:{credential}", 60) > CREDENTIAL_CALLS_PER_MINUTE
	)
	if over_user or over_cred:
		raise CapabilityError("rate_limited", "Too many capability calls. Try again in a minute.")


def enforce_capability_quota(doc, user: str) -> None:
	per_hour = int(doc.max_calls_per_hour or 0) or DEFAULT_CALLS_PER_HOUR
	if _count(f"huf:mcp-cap:rph:{user}:{doc.capability_key}", 3600) > per_hour:
		raise CapabilityError("rate_limited", "This capability's hourly limit was reached.")


# ------------------------------------------------------------------ active agent runs
def max_active_agent_runs() -> int:
	value = cint(frappe.conf.get("huf_mcp_max_active_agent_runs_per_user"))
	return value if value > 0 else DEFAULT_MAX_ACTIVE_AGENT_RUNS


def _slot(user: str) -> str:
	return frappe.cache.make_key(f"huf:mcp-cap:agent-runs:{user}")


def _load(user: str) -> list[str]:
	raw = frappe.cache.get(_slot(user))
	try:
		return [str(i) for i in json.loads(raw)] if raw else []
	except (ValueError, TypeError):
		return []


def _recount(user: str) -> list[str]:
	"""Rebuild the slot list from Agent Run rows after the cache entry was lost."""
	cutoff = frappe.utils.add_to_date(None, seconds=-_ACTIVE_TTL)  # in the site time zone, like creation
	return frappe.db.get_values(
		"Agent Run",
		{"owner": user, "status": ("in", ACTIVE_RUN_STATES), "creation": (">", cutoff)},
		"name",
		pluck="name",
		order_by="creation desc",
		limit=50,
	)


def _save(user: str, ids: list[str]) -> None:
	frappe.cache.set(_slot(user), json.dumps(ids), ex=_ACTIVE_TTL)


def _live(ids: list[str]) -> set[str]:
	# Agent Run is read here only for the status of runs this user started via the gateway.
	return set(
		frappe.get_all(
			"Agent Run", filters={"name": ("in", ids), "status": ("in", ACTIVE_RUN_STATES)}, pluck="name"
		)
	)


def _pending_alive(entry: str) -> bool:
	try:
		return time.time() - int(entry.split(":")[1]) < _PENDING_TTL
	except (IndexError, ValueError):
		return False


def _prune(ids: list[str]) -> list[str]:
	"""Drop finished runs and expired placeholders."""
	runs = [i for i in ids if not i.startswith(_PENDING_PREFIX)]
	live = _live(runs) if runs else set()
	return [i for i in ids if (_pending_alive(i) if i.startswith(_PENDING_PREFIX) else i in live)]


class _UserLock:
	"""Short redis lock serialising slot changes of one user across workers and threads."""

	def __init__(self, user: str):
		self.lock = frappe.cache.lock(
			f"huf:mcp-cap:agent-runs-lock:{user}", timeout=_LOCK_TTL, blocking_timeout=_LOCK_WAIT
		)

	def __enter__(self):
		if not self.lock.acquire():
			raise CapabilityError("too_many_active_runs", "The gateway is busy. Try again shortly.")
		return self

	def __exit__(self, *exc):
		with contextlib.suppress(Exception):  # the lock may already have expired
			self.lock.release()


def reserve_agent_run(user: str) -> str:
	"""Atomically take one slot or refuse; returns the placeholder token to pass to ``track_agent_run``
	(or ``release_agent_run`` when the run fails to start)."""
	with _UserLock(user):
		raw = frappe.cache.get(_slot(user))
		active = _prune(_load(user) if raw else _recount(user))
		if len(active) >= max_active_agent_runs():
			_save(user, active)
			raise CapabilityError(
				"too_many_active_runs",
				"Too many agent runs are still in progress. Try again when one finishes.",
			)
		token = f"{_PENDING_PREFIX}{int(time.time())}:{uuid.uuid4().hex}"
		_save(user, [*active, token])
		return token


def track_agent_run(user: str, run_id, token: str | None = None) -> None:
	"""Record the started run, replacing the reservation placeholder when given."""
	with _UserLock(user):
		ids = [i for i in _load(user) if i != token]
		if run_id:
			ids = [*ids, str(run_id)][-50:]
		_save(user, ids)


def release_agent_run(user: str, token: str | None) -> None:
	if token:
		track_agent_run(user, None, token)
