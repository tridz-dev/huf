"""Run count and last-run time shown in the agent header.

``Agent.total_run`` / ``Agent.last_run`` are denormalized and only written when a run starts
through two code paths, so agents with older runs (after an upgrade) or runs from other paths
show "Last run never - 0 runs". The header reads the live numbers instead; rows with a NULL
``start_time`` fall back to ``creation``.
"""

import frappe

from huf.ai.providers.cost_source import resolve_cost_source  # noqa: F401  (re-export)


# Run kinds that are not real user runs and must not move the agent header counts.
EXCLUDED_RUN_KINDS = ("draft_test", "eval")


def live_run_stats(agent_name: str) -> tuple[int, object]:
	"""(count, newest timestamp) of the agent's real runs, excluding draft tests and eval runs."""
	rows = frappe.db.sql(
		"""select count(*), max(coalesce(start_time, creation)) from `tabAgent Run`
		where agent=%s and coalesce(run_kind, '') not in %s""",
		(agent_name, EXCLUDED_RUN_KINDS),
	)
	count, newest = rows[0] if rows else (0, None)
	return int(count or 0), newest


def reconcile_stats(stored_total, stored_last, live_total, live_last) -> tuple[int, object]:
	"""Prefer the live numbers whenever they show more than the stored ones."""
	total = max(int(stored_total or 0), int(live_total or 0))
	last = stored_last
	if live_last and (not stored_last or str(live_last) > str(stored_last)):
		last = live_last
	return total, last


def mark_run_citations(run_name, answer):
	"""Lazy wrapper: the citation post-check imports knowledge modules, so import on use."""
	from huf.ai.knowledge.citations.postcheck import mark_run_citations as _mark

	return _mark(run_name, answer)
