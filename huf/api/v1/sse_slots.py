"""Bounded tail slots for Server-Sent Events streams (Q-50b).

A stream runs on a web (gunicorn) worker for as long as it tails, so many open streams can take every worker. Each
tailing stream holds a lease in Redis. Two caps bound the leases: one per site (`huf_sse_max_streams`, default a
quarter of `gunicorn_workers`, at least 1, or 2 when that is unknown) and one per user (`huf_sse_max_streams_per_user`,
default 2). A stream that gets no lease still replays what is there, then ends at once with an SSE `retry:` hint, so the
client reconnects later (it polls) instead of holding a worker. A lease expires on its own shortly after the longest
tail, so a worker that dies cannot leak one.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator

import frappe

SITE_CAP_KEY = "huf_sse_max_streams"
USER_CAP_KEY = "huf_sse_max_streams_per_user"
DEFAULT_USER_CAP = 2
LEASE_GRACE_SECONDS = 30
RETRY_MS = 5000
BUSY = f"retry: {RETRY_MS}\n: no stream slot free; reconnect with Last-Event-ID\n\n"
_LEASES = "huf_sse_leases"


def _int(value, default: int) -> int:
	try:
		return max(0, int(value))
	except (TypeError, ValueError):
		return default


def site_cap() -> int:
	if frappe.conf.get(SITE_CAP_KEY) is not None:
		return _int(frappe.conf.get(SITE_CAP_KEY), 0)
	workers = _int(frappe.conf.get("gunicorn_workers"), 0)
	return max(1, workers // 4) if workers else 2


def user_cap() -> int:
	return _int(frappe.conf.get(USER_CAP_KEY, DEFAULT_USER_CAP), DEFAULT_USER_CAP)


def acquire(user: str, tail_seconds: float) -> str | None:
	"""A lease for one tailing stream of ``user``, or None when a cap is reached (or Redis cannot answer)."""
	try:
		cache, now = frappe.cache, time.time()
		key = cache.make_key(_LEASES)
		member = f"{user}\x00{uuid.uuid4().hex}"
		cache.zremrangebyscore(key, "-inf", now)
		cache.zadd(key, {member: now + tail_seconds + LEASE_GRACE_SECONDS})
		cache.expire(key, int(tail_seconds + LEASE_GRACE_SECONDS) + 60)
		live = [m.decode() if isinstance(m, bytes) else m for m in cache.zrange(key, 0, -1)]
		mine = sum(1 for m in live if m.split("\x00", 1)[0] == user)
		if len(live) > site_cap() or mine > user_cap():
			cache.zrem(key, member)  # fail closed: two racing streams may both lose, never both win
			return None
		return member
	except Exception:
		return None


def release(lease: str | None) -> None:
	if not lease:
		return
	try:
		frappe.cache.zrem(frappe.cache.make_key(_LEASES), lease)
	except Exception:
		pass  # the lease expires on its own


def bounded(user: str, stream: Callable[[float], Iterator[str]], tail_seconds: float) -> Iterator[str]:
	"""Run ``stream(tail)`` with a lease (full tail) or without one (replay only, then ``BUSY``)."""
	lease = acquire(user, tail_seconds)

	def run() -> Iterator[str]:
		try:
			yield from stream(tail_seconds if lease else 0)
			if not lease:
				yield BUSY
		finally:
			release(lease)

	return run()
