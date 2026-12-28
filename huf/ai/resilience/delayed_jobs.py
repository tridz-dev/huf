"""Delayed background jobs that never hold a worker while they wait.

Frappe runs RQ workers with RQ's own scheduler switched off, so ``Queue.enqueue_in`` jobs are never
released, and the old pattern (``time.sleep`` inside the job, then enqueue) holds a worker for the
whole wait. On a one-worker site that queued every inbound message behind the waiting retries.

``enqueue_after(method, seconds, queue=..., **kwargs)`` keeps the job in a per-site sorted set in the
queue Redis (score = due time) until it is due, then enqueues it normally, as the user who asked.
Due jobs are released by:

- ``release_after_job``: the ``after_job`` hook, so a busy site releases them as soon as any job ends;
- ``tick``: one job on the ``long`` queue (served after ``short`` and ``default``) that re-enqueues
  itself while jobs wait. It sleeps (at most ``TICK_SLEEP_SECONDS``) only when no queue has work, so
  an idle site still releases on time and a busy one never waits behind it for more than a moment;
- ``scheduler_release`` in the scheduler's ``all`` event, a backstop that also restarts a lost tick
  (each ``enqueue_after`` restarts it too: the tick is found by its job id).

Releasing claims each job with ``ZREM``, so two releasers never enqueue it twice. A job is
best-effort like any RQ job: Redis must keep its data for a pending job to survive a restart.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

import frappe

TICK_SLEEP_SECONDS = 1.0
BUSY_PAUSE_SECONDS = 0.05
TICK_RUNNING_TTL_SECONDS = 30
RELEASE_BATCH = 100
_TICK_METHOD = "huf.ai.resilience.delayed_jobs.tick"
_TICK_JOB_IDS = ("huf-delayed-tick-a", "huf-delayed-tick-b")


def _conn():
	from frappe.utils.background_jobs import get_redis_conn

	return get_redis_conn()


def _set_key() -> str:
	return f"{frappe.local.site}:huf:delayed_jobs"


def _guard_key() -> str:
	return f"{frappe.local.site}:huf:delayed_jobs:starting"


def _running_key() -> str:
	return f"{frappe.local.site}:huf:delayed_jobs:running"


def enqueue_after(method: str, seconds: float, *, queue: str = "default", timeout: int | None = None,
		enqueue_after_commit: bool = True, **kwargs: Any) -> None:
	"""Enqueue ``method(**kwargs)`` on ``queue`` once ``seconds`` have passed, without holding a worker.

	``seconds <= 0`` enqueues at once. ``kwargs`` must be JSON-serialisable. With
	``enqueue_after_commit`` (default) nothing is scheduled unless the current transaction commits.
	"""
	if not seconds or seconds <= 0:
		frappe.enqueue(method, queue=queue, timeout=timeout, enqueue_after_commit=enqueue_after_commit, **kwargs)
		return
	entry = json.dumps({
		"id": uuid.uuid4().hex, "method": method, "queue": queue, "timeout": timeout,
		"user": frappe.session.user, "kwargs": kwargs,
	}, sort_keys=True, default=str)
	due = time.time() + float(seconds)

	def schedule():
		_conn().zadd(_set_key(), {entry: due})
		_ensure_tick()

	if enqueue_after_commit:
		frappe.db.after_commit.add(schedule)
	else:
		schedule()


def pending(limit: int = 100) -> list[tuple[dict, float]]:
	"""The waiting jobs as (entry, due epoch), soonest first (inspection and tests)."""
	rows = _conn().zrange(_set_key(), 0, limit - 1, withscores=True)
	return [(json.loads(member), score) for member, score in rows]


def release_due(limit: int = RELEASE_BATCH) -> int:
	"""Enqueue every job whose time has come (up to ``limit``). Returns how many were released."""
	conn = _conn()
	key = _set_key()
	released = 0
	for member in conn.zrangebyscore(key, "-inf", time.time(), start=0, num=limit):
		if not conn.zrem(key, member):
			continue  # another releaser claimed it
		try:
			_enqueue_entry(json.loads(member))
			released += 1
		except Exception:
			frappe.log_error(frappe.get_traceback(), "Delayed job could not be released")
	return released


def _enqueue_entry(entry: dict) -> None:
	session = frappe.local.session
	previous = session.user
	session.user = entry.get("user") or previous  # frappe.enqueue runs the job as the session user
	try:
		frappe.enqueue(entry["method"], queue=entry.get("queue") or "default", timeout=entry.get("timeout"),
			**(entry.get("kwargs") or {}))
	finally:
		session.user = previous


def release_after_job(method: str | None = None, kwargs: dict | None = None, result: Any = None) -> None:
	"""``after_job`` hook: release what is due. Never raises (it runs after every job)."""
	if method == _TICK_METHOD:
		return
	try:
		if _conn().zcard(_set_key()):
			release_due()
	except Exception:
		pass


def scheduler_release() -> None:
	"""Scheduler ``all`` event: release what is due and restart the tick if jobs still wait."""
	release_due()
	if _conn().zcard(_set_key()):
		_ensure_tick()


def _tick_queued() -> bool:
	from frappe.utils.background_jobs import is_job_enqueued

	return any(is_job_enqueued(job_id) for job_id in _TICK_JOB_IDS)


def _ensure_tick() -> None:
	"""Start the tick unless one is queued or running (found by its job id, so a lost tick is restarted)."""
	conn = _conn()
	if not conn.set(_guard_key(), 1, nx=True, ex=5):
		return  # another process is starting it right now
	try:
		if not _tick_queued():
			_enqueue_tick(_TICK_JOB_IDS[0])
	finally:
		conn.delete(_guard_key())


def _enqueue_tick(job_id: str) -> None:
	frappe.enqueue(_TICK_METHOD, queue="long", timeout=120, job_id=job_id, job_n=job_id)


def _other_work_waiting() -> bool:
	from frappe.utils.background_jobs import get_queue, get_queues_timeout

	return any(get_queue(name).count for name in get_queues_timeout())


def tick(job_n: str | None = None) -> None:
	"""Release due jobs; while jobs still wait, run again after the other queued work.

	The tick alternates between two job ids (it cannot re-enqueue its own while running). A tick that finds
	another one running returns, so a duplicate never doubles the chain.
	"""
	conn = _conn()
	if not conn.set(_running_key(), 1, nx=True, ex=TICK_RUNNING_TTL_SECONDS):
		return
	try:
		release_due()
		soonest = conn.zrange(_set_key(), 0, 0, withscores=True)
		wait = soonest[0][1] - time.time() if soonest else 0
		if wait > 0:
			# Sleep only while no queue has work (a short pause otherwise, so a worker that serves only
			# ``long`` never spins); a worker serving every queue runs this only after short and default.
			time.sleep(min(wait, TICK_SLEEP_SECONDS if not _other_work_waiting() else BUSY_PAUSE_SECONDS))
			release_due()
	finally:
		conn.delete(_running_key())  # before the next tick is queued, so it can never find this one running
	if conn.zcard(_set_key()):
		_enqueue_tick(_TICK_JOB_IDS[1] if job_n == _TICK_JOB_IDS[0] else _TICK_JOB_IDS[0])
