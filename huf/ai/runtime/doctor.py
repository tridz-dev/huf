"""Queue doctor: per-queue length, workers and oldest job age (T01-PR1)."""

from __future__ import annotations

import time

import frappe

from huf.ai.runtime.queues import DEFAULT_QUEUE_MAP, resolve_queue


def _conn():
	from frappe.utils.background_jobs import get_redis_conn

	return get_redis_conn()


def is_registered(queue: str) -> bool:
	"""Frappe only accepts short/default/long plus queues declared under
	``workers`` in common_site_config.json; anything else makes
	``frappe.enqueue`` throw ``Queue should be one of ...``."""
	from frappe.utils.background_jobs import get_queues_timeout

	return queue in get_queues_timeout()


def worker_count(queue: str) -> int:
	"""Number of live RQ workers listening on ``queue``."""
	from frappe.utils.background_jobs import generate_qname
	from rq import Worker

	target = generate_qname(queue)
	return sum(1 for w in Worker.all(connection=_conn()) if target in w.queue_names())


def _queue_stats(queue: str) -> dict:
	from frappe.utils.background_jobs import get_queue

	registered = is_registered(queue)
	row = {"queue": queue, "registered": registered, "length": None, "workers": worker_count(queue), "oldest_job_age_s": None}
	if not registered:
		return row
	q = get_queue(queue)
	row["length"] = q.count
	try:
		ids = q.job_ids[:1]
		job = q.fetch_job(ids[0]) if ids else None
		if job and job.enqueued_at:
			row["oldest_job_age_s"] = max(0, int(time.time() - job.enqueued_at.timestamp()))
	except Exception:
		pass
	return row


def huf_queues() -> list[str]:
	names = set(DEFAULT_QUEUE_MAP.values())
	for kind in DEFAULT_QUEUE_MAP:
		names.add(resolve_queue(kind)[0])
	try:  # pool queues are validated by the router and covered by the doctor (T01-PR3)
		from huf.ai.runtime.pools import load_pool

		for pn in frappe.get_all("Runtime Pool", filters={"disabled": 0}, pluck="name"):
			pool = load_pool(pn)
			if pool and pool.queue:
				names.add(pool.queue)
	except Exception:
		pass
	return sorted(names)


def queue_health() -> dict:
	rows, warnings = [], []
	for name in huf_queues():
		try:
			row = _queue_stats(name)
		except Exception as e:
			row = {"queue": name, "length": None, "workers": None, "oldest_job_age_s": None, "error": str(e)}
		rows.append(row)
		if row.get("registered") is False:
			warnings.append(
				f"Queue {name!r} is not declared in common_site_config.json 'workers'; "
				f"frappe.enqueue will reject it. Add {{\"workers\": {{\"{name}\": {{\"timeout\": 1800}}}}}}."
			)
		elif row.get("workers") == 0:
			warnings.append(f"Queue {name!r} has no workers; jobs routed there will not run.")
	kinds = {k: resolve_queue(k)[0] for k in DEFAULT_QUEUE_MAP}
	return {"queues": rows, "kinds": kinds, "warnings": warnings}
