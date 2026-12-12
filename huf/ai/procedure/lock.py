# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Exclusive Redis lease for advancing one Agent Procedure Run."""

from uuid import uuid4

import frappe
from redis.exceptions import RedisError

RUN_LOCK_TTL = 600

_RENEW_LEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('EXPIRE', KEYS[1], ARGV[2])
end
return 0
"""
_RELEASE_LEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


class ProcedureRunLock:
	"""Hold a nonblocking lease and expose acquisition status to the runner."""

	def __init__(self, run_name: str, ttl: int = RUN_LOCK_TTL):
		self.run_name = run_name
		self.ttl = ttl
		self._owner: str | None = None

	@property
	def owner(self) -> str | None:
		return self._owner

	@property
	def acquired(self) -> bool:
		return self._owner is not None

	def __enter__(self):
		self._owner = acquire_run_lock(self.run_name, self.ttl)
		return self

	def __exit__(self, exc_type, exc_val, exc_tb):
		if self._owner is not None:
			release_run_lock(self.run_name, self._owner)
			self._owner = None
		return False


def acquire_run_lock(run_name: str, ttl: int = RUN_LOCK_TTL) -> str | None:
	"""Return the lease owner token if the run was free."""
	owner = uuid4().hex
	if frappe.cache().set(_run_lock_key(run_name), owner, ex=ttl, nx=True):
		return owner
	return None


def extend_run_lock(run_name: str, owner: str, ttl: int = RUN_LOCK_TTL) -> bool | None:
	"""Refresh the lease if it still belongs to this holder.

	Returns False when the lease is no longer ours, True when renewed, None when unknown (redis error).
	"""
	try:
		renewed = frappe.cache().eval(_RENEW_LEASE, 1, _run_lock_key(run_name), owner, ttl)
		return None if renewed is None else bool(renewed)
	except (RuntimeError, OSError, AttributeError, KeyError, RedisError) as exc:
		frappe.logger("huf").debug(f"Procedure run lock heartbeat failed for {run_name}: {exc!s}")
		return None


def release_run_lock(run_name: str, owner: str) -> None:
	"""Release the lease if it still belongs to this holder."""
	try:
		frappe.cache().eval(_RELEASE_LEASE, 1, _run_lock_key(run_name), owner)
	except (RuntimeError, OSError, AttributeError, KeyError, RedisError) as exc:
		frappe.logger("huf").debug(f"Procedure run lock release failed for {run_name}: {exc!s}")


def _run_lock_key(run_name: str) -> str:
	# Raw redis calls bypass Frappe's site prefix, so scope the key to the site explicitly.
	site = getattr(frappe.local, "site", None) or ""
	return f"agent_procedure_run_lock_{site}_{run_name}"
