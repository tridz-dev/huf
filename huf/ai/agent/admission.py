# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Opt-in admission control (backpressure) for normal agent runs.

Off unless configured in site config; with nothing set, behaviour is unchanged:

* ``huf_max_active_agent_runs``: most Queued + Started runs on the site.
* ``huf_max_active_agent_runs_per_agent``: the same, per agent.
* ``huf_max_queued_agent_runs``: most runs waiting in Queued (queue-depth backpressure).

Over a cap a new run is rejected up front with ``frappe.TooManyRequestsError`` (HTTP 429) before any
conversation or run row is written. Queue-first runs already wait as Queued, so the queued cap is what
bounds that wait.

Nothing is counted in the cache: occupancy is read from Agent Run rows (Queued/Started, created within
``STALE_SECONDS``), so a finished, failed or crashed run frees its slot as soon as its row leaves the
active states (``sweep_stale_runs`` fails dead Started rows). This is a soft cap: simultaneous
admissions can overshoot by a few runs because the row is inserted after the check. Child runs
(``parent_run`` set), eval runs and idempotent replays are not limited, so a parent never waits on
its own child.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import cint

ACTIVE_STATES = ("Queued", "Started")
STALE_SECONDS = 6 * 3600
EVAL_RUN_KIND = "eval"


def _conf_int(key: str) -> int:
	return max(cint(frappe.conf.get(key)), 0)


def limits() -> dict[str, int]:
	return {
		"active": _conf_int("huf_max_active_agent_runs"),
		"per_agent": _conf_int("huf_max_active_agent_runs_per_agent"),
		"queued": _conf_int("huf_max_queued_agent_runs"),
	}


def decide(conf: dict[str, int], counter) -> str | None:
	"""Return the user-facing refusal message, or None to admit.

	``counter(states, agent=None)`` returns the number of runs in ``states``; it is only called for
	caps that are set.
	"""
	if conf["active"] and counter(ACTIVE_STATES) >= conf["active"]:
		return _("The system is busy: {0} agent runs are already in progress. Please try again shortly.").format(
			conf["active"]
		)
	if conf["per_agent"] and conf.get("agent") and counter(ACTIVE_STATES, conf["agent"]) >= conf["per_agent"]:
		return _("This agent is busy: {0} of its runs are already in progress. Please try again shortly.").format(
			conf["per_agent"]
		)
	if conf["queued"] and counter(("Queued",)) >= conf["queued"]:
		return _("Too many agent runs are waiting in the queue ({0}). Please try again shortly.").format(
			conf["queued"]
		)
	return None


def _count_runs(states, agent=None) -> int:
	from frappe.query_builder.functions import Coalesce, Count

	cutoff = frappe.utils.add_to_date(None, seconds=-STALE_SECONDS)  # site time zone, like creation
	run = frappe.qb.DocType("Agent Run")
	query = (
		frappe.qb.from_(run)
		.select(Count("*"))
		.where(run.status.isin(list(states)))
		.where(run.creation > cutoff)
		.where(Coalesce(run.run_kind, "") != EVAL_RUN_KIND)
	)
	if agent:
		query = query.where(run.agent == agent)
	return cint(query.run()[0][0])


def admission_message(agent_name: str, is_child: bool = False) -> str | None:
	"""Refusal message when a new run for ``agent_name`` is over a configured cap, else None."""
	if is_child:
		return None
	conf = limits()
	if not any(conf.values()):
		return None
	return decide({**conf, "agent": agent_name}, _count_runs)
