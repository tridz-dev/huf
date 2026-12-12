"""Retention, legacy backfill and write-volume guard for ``Agent Trace Span`` (T03-PR8).

* ``prune_trace_spans`` is the daily scheduler job. Spans older than the retention window are deleted in
  bounded batches (each batch commits on its own, so a long prune never holds one large transaction).
  Only the ``Agent Trace Span`` table is touched: Agent Run, Agent Flow Run and Agent Tool Call rows are
  never selected or deleted here.
* ``backfill_trace_ids`` is an operator command (``bench execute``), never run by ``migrate``. It stamps a
  trace id on legacy ``Agent Run`` rows that predate T03-PR1. It is batched and resumable: a stamped row
  is no longer selected, so re-running continues where it stopped.
* ``span_write_stats`` reports the row count and the rows written per day, so the perf guard can compare
  write volume against the sampling and retention settings.

Retention window: site config ``huf_trace_span_retention_days`` (default 30). ``0`` keeps everything.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_to_date, cint, now_datetime

from huf.ai.observability.ids import new_trace_id

SPAN_DOCTYPE = "Agent Trace Span"
RUN_DOCTYPE = "Agent Run"
CONF_KEY = "huf_trace_span_retention_days"
DEFAULT_RETENTION_DAYS = 30
BATCH = 1000
MAX_BATCHES_PER_RUN = 50  # bounds one scheduler tick; the next tick continues the prune


def retention_days() -> int:
	raw = frappe.conf.get(CONF_KEY)
	if raw is None or raw == "":
		return DEFAULT_RETENTION_DAYS
	return max(cint(raw), 0)


def prune_trace_spans(
	days: int | None = None, batch_size: int = BATCH, max_batches: int = MAX_BATCHES_PER_RUN
) -> int:
	"""Delete span rows whose ``started_at`` is older than ``days``. Returns the number deleted.

	Stops after ``max_batches`` batches; a shorter batch ends the loop early. ``days=0`` disables pruning.
	"""
	if days is None:
		days = retention_days()
	if days <= 0:
		return 0
	cutoff = add_to_date(now_datetime(), days=-days)
	deleted = 0
	for _ in range(max_batches):
		names = frappe.get_all(
			SPAN_DOCTYPE,
			filters={"started_at": ["<", cutoff]},
			pluck="name",
			order_by="started_at asc",
			limit=batch_size,
		)
		if not names:
			break
		frappe.db.delete(SPAN_DOCTYPE, {"name": ["in", names]})
		frappe.db.commit()
		deleted += len(names)
		if len(names) < batch_size:
			break
	return deleted


def backfill_trace_ids(
	batch_size: int = BATCH, dry_run: bool = False, max_batches: int | None = None
) -> dict:
	"""Stamp ``trace_id`` on legacy Agent Run rows that have none. Off by default: run via ``bench execute``.

	A run whose flow run already carries a trace id inherits it (so a flow's runs share one trace). Other
	runs get a fresh id, one per run, which is the per-run trace model. Only ``trace_id`` is written, and it
	is written with ``set_value`` (which bypasses the write guard). Returns counts.
	"""
	stamped = 0
	inherited = 0
	batches = 0
	offset = 0  # dry runs write nothing, so page through the unstamped rows instead of re-reading batch 1
	while True:
		if max_batches is not None and batches >= max_batches:
			break
		rows = frappe.get_all(
			RUN_DOCTYPE,
			filters={"trace_id": ["in", ["", None]]},
			fields=["name", "flow_run"],
			order_by="creation asc",
			limit=batch_size,
			start=offset if dry_run else 0,
		)
		if not rows:
			break
		batches += 1
		if dry_run:
			offset += len(rows)
		flow_runs = {r.flow_run for r in rows if r.flow_run}
		flow_traces = {}
		if flow_runs:
			flow_traces = dict(
				frappe.get_all(
					"Agent Flow Run",
					filters={"name": ["in", list(flow_runs)], "trace_id": ["is", "set"]},
					fields=["name", "trace_id"],
					as_list=True,
				)
			)
		for row in rows:
			trace_id = flow_traces.get(row.flow_run) if row.flow_run else None
			if trace_id:
				inherited += 1
			else:
				trace_id = new_trace_id()
			if not dry_run:
				frappe.db.set_value(RUN_DOCTYPE, row.name, "trace_id", trace_id, update_modified=False)
			stamped += 1
		if not dry_run:
			frappe.db.commit()
		if len(rows) < batch_size:
			break
	return {"stamped": stamped, "inherited_from_flow": inherited, "batches": batches, "dry_run": dry_run}


def span_write_stats(days: int = 7) -> dict:
	"""Row count and per-day write volume of the span table over the last ``days`` days."""
	cutoff = add_to_date(now_datetime(), days=-days)
	total = frappe.db.count(SPAN_DOCTYPE)
	per_day = frappe.db.sql(
		"""select date(started_at) as day, count(*) from `tabAgent Trace Span`
		where started_at >= %s group by date(started_at) order by day""",
		(cutoff,),
	)
	return {
		"total_rows": total,
		"retention_days": retention_days(),
		"per_day": [{"day": str(d), "rows": int(c)} for d, c in per_day],
	}
