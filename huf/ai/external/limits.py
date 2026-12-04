# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Rate and concurrency limits for the published-capability gateway.

* ``count_call``: every ``tools/call`` (discover and invoke, refused or not) counts against a
  per-user and a per-credential minute window *before* any capability data is loaded.
* ``enforce_capability_quota``: the per-user hourly quota of one capability
  (``max_calls_per_hour``, default ``DEFAULT_CALLS_PER_HOUR``), counted once a call is valid.
* ``reserve_agent_run`` / ``track_agent_run``: at most ``huf_mcp_max_active_agent_runs_per_user``
  (site config, default ``DEFAULT_MAX_ACTIVE_AGENT_RUNS``) Agent runs started through the gateway
  may be Queued or Started for one user at a time. This is a best-effort guard (two calls racing
  in the same instant can both pass), not a hard semaphore.
"""

from __future__ import annotations

import json

import frappe
from frappe.utils import cint

from huf.ai.external.capabilities import CapabilityError

CALLS_PER_MINUTE = 60
CREDENTIAL_CALLS_PER_MINUTE = 60
DEFAULT_CALLS_PER_HOUR = 600
DEFAULT_MAX_ACTIVE_AGENT_RUNS = 3
ACTIVE_RUN_STATES = ("Queued", "Started")
_ACTIVE_TTL = 24 * 3600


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


def _active_ids(user: str) -> list[str]:
	raw = frappe.cache.get(_slot(user))
	try:
		ids = [str(i) for i in json.loads(raw)] if raw else []
	except (ValueError, TypeError):
		ids = []
	if not ids:
		return []
	# Agent Run is read here only for the status of runs this user started via the gateway.
	live = frappe.get_all(
		"Agent Run", filters={"name": ("in", ids), "status": ("in", ACTIVE_RUN_STATES)}, pluck="name"
	)
	return [i for i in ids if i in set(live)]


def reserve_agent_run(user: str) -> None:
	"""Refuse a new gateway Agent run while the user already has the maximum active."""
	active = _active_ids(user)
	frappe.cache.set(_slot(user), json.dumps(active), ex=_ACTIVE_TTL)
	if len(active) >= max_active_agent_runs():
		raise CapabilityError(
			"too_many_active_runs", "Too many agent runs are still in progress. Try again when one finishes."
		)


def track_agent_run(user: str, run_id) -> None:
	if not run_id:
		return
	raw = frappe.cache.get(_slot(user))
	try:
		ids = json.loads(raw) if raw else []
	except (ValueError, TypeError):
		ids = []
	ids = [*ids, str(run_id)][-50:]
	frappe.cache.set(_slot(user), json.dumps(ids), ex=_ACTIVE_TTL)
