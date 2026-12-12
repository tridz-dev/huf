"""Pool admission control (T01-PR3).

State is a Redis sorted set of run ids per pool (and per pool+tenant), the
score being the expiry timestamp. Membership is refreshed by the run heartbeat
and expired members are dropped on every admission and by ``sweep``, so a
crashed worker's slot always self-heals (no integer counters to drift). The
check-and-add is one Lua call, so it is atomic across workers.

Outcomes: ADMITTED, WAIT (pool at cap: leave the run ``Queued``),
QUOTA (tenant over quota: fail fast).
"""

from __future__ import annotations

import threading
import time

import frappe

ADMITTED = "admitted"
WAIT = "wait"
QUOTA = "quota"

DEFAULT_TTL_S = 600

_LUA = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', ARGV[2])
local exp = tonumber(ARGV[2]) + tonumber(ARGV[3])
if redis.call('ZSCORE', KEYS[1], ARGV[1]) then
  redis.call('ZADD', KEYS[1], exp, ARGV[1]); redis.call('ZADD', KEYS[2], exp, ARGV[1]); return 1
end
local tcap = tonumber(ARGV[5])
if tcap > 0 and redis.call('ZCARD', KEYS[2]) >= tcap then return -1 end
local cap = tonumber(ARGV[4])
if cap > 0 and redis.call('ZCARD', KEYS[1]) >= cap then return 0 end
redis.call('ZADD', KEYS[1], exp, ARGV[1]); redis.call('ZADD', KEYS[2], exp, ARGV[1])
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]) * 4); redis.call('EXPIRE', KEYS[2], tonumber(ARGV[3]) * 4)
return 1
"""


def pool_key(pool: str) -> str:
	return f"huf:pool:{pool}:runs"


def tenant_key(pool: str, tenant: str) -> str:
	return f"huf:pool:{pool}:tenant:{tenant}"


class RedisBackend:
	def __init__(self, conn=None):
		self._conn = conn

	def _c(self):
		return self._conn or frappe.cache()

	def _k(self, key):
		c = self._c()
		return c.make_key(key) if hasattr(c, "make_key") else key

	def admit(self, pkey, tkey, run_id, now, ttl, cap, tcap) -> int:
		return int(self._c().eval(_LUA, 2, self._k(pkey), self._k(tkey), run_id, now, ttl, cap, tcap))

	def release(self, pkey, tkey, run_id):
		c = self._c()
		c.zrem(self._k(pkey), run_id)
		c.zrem(self._k(tkey), run_id)

	def refresh(self, pkey, tkey, run_id, expiry):
		c = self._c()
		for k in (pkey, tkey):
			if c.zscore(self._k(k), run_id) is not None:
				c.zadd(self._k(k), {run_id: expiry})

	def members(self, pkey, now) -> list[str]:
		c = self._c()
		k = self._k(pkey)
		c.zremrangebyscore(k, "-inf", now)
		return [m.decode() if isinstance(m, bytes) else m for m in c.zrange(k, 0, -1)]


class MemoryBackend:
	"""In-process equivalent of RedisBackend (unit tests, thread-safe)."""

	def __init__(self):
		self._z: dict[str, dict[str, float]] = {}
		self._lock = threading.Lock()

	def _prune(self, key, now):
		z = self._z.setdefault(key, {})
		for m in [m for m, s in z.items() if s <= now]:
			del z[m]
		return z

	def admit(self, pkey, tkey, run_id, now, ttl, cap, tcap) -> int:
		with self._lock:
			p, t = self._prune(pkey, now), self._prune(tkey, now)
			exp = now + ttl
			if run_id in p:
				p[run_id] = t[run_id] = exp
				return 1
			if tcap > 0 and len(t) >= tcap:
				return -1
			if cap > 0 and len(p) >= cap:
				return 0
			p[run_id] = t[run_id] = exp
			return 1

	def release(self, pkey, tkey, run_id):
		with self._lock:
			self._z.get(pkey, {}).pop(run_id, None)
			self._z.get(tkey, {}).pop(run_id, None)

	def refresh(self, pkey, tkey, run_id, expiry):
		with self._lock:
			for k in (pkey, tkey):
				if run_id in self._z.get(k, {}):
					self._z[k][run_id] = expiry

	def members(self, pkey, now) -> list[str]:
		with self._lock:
			return sorted(self._prune(pkey, now))


_backend = None


def get_backend():
	return _backend or RedisBackend()


def set_backend(backend):
	"""Test hook: swap the state store (``None`` restores Redis)."""
	global _backend
	_backend = backend


def tenant_cap(quota: dict | None, roles) -> int:
	"""Effective per-tenant cap (0 = unlimited): the tightest of per_user and matching role caps."""
	if not quota:
		return 0
	caps = []
	if quota.get("per_user"):
		caps.append(int(quota["per_user"]))
	for role, n in (quota.get("roles") or {}).items():
		if role in roles and n:
			caps.append(int(n))
	return min(caps) if caps else 0


def try_admit(pool, run_id: str, tenant: str, roles=(), ttl: int = DEFAULT_TTL_S, now=None) -> str:
	"""Admit ``run_id`` into ``pool`` (a ``pools.Pool``). Idempotent for an admitted run."""
	now = time.time() if now is None else now
	cap = int(pool.max_concurrency or 0)
	tcap = tenant_cap(pool.tenant_quota, roles)
	if not cap and not tcap:
		return ADMITTED  # nothing to enforce: stay out of Redis entirely
	code = get_backend().admit(
		pool_key(pool.name), tenant_key(pool.name, tenant), run_id, now, ttl, cap, tcap
	)
	return {1: ADMITTED, 0: WAIT, -1: QUOTA}[code]


def release(pool_name: str, run_id: str, tenant: str):
	try:
		get_backend().release(pool_key(pool_name), tenant_key(pool_name, tenant), run_id)
	except Exception as exc:  # releasing must never mask the run outcome; TTL self-heals
		frappe.logger("huf").warning(f"Pool release failed for {run_id}: {exc!s}")


def refresh(pool_name: str, run_id: str, tenant: str, ttl: int = DEFAULT_TTL_S, now=None):
	now = time.time() if now is None else now
	get_backend().refresh(pool_key(pool_name), tenant_key(pool_name, tenant), run_id, now + ttl)


def active_runs(pool_name: str, now=None) -> list[str]:
	return get_backend().members(pool_key(pool_name), time.time() if now is None else now)


def sweep(pool_name: str, now=None) -> list[str]:
	"""Drop expired members and members whose Agent Run is no longer ``Started``/``Queued``."""
	live = []
	for run_id in active_runs(pool_name, now):
		status = frappe.db.get_value("Agent Run", run_id, "status")
		if status in ("Started", "Queued"):
			live.append(run_id)
		else:
			tenant = frappe.db.get_value("Agent Run", run_id, "owner") or ""
			release(pool_name, run_id, tenant)
	return live
