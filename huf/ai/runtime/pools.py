"""Runtime Pool resolution and run admission (T01-PR3).

No pool configured (the default) means today's behaviour exactly.
Precedence: Agent.runtime_pool > Execution Profile.pool > site conf
``huf_default_runtime_pool``. A missing or disabled pool resolves to None.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import frappe

from huf.ai.runtime import admission

PRIORITY_SUFFIX = {"Normal": "", "High": "-high", "Low": "-low"}
WAIT_KEY = "huf:pool:wait:{run_id}"


class PoolQuotaExceeded(frappe.ValidationError):
	"""Tenant is over its pool quota; the run fails fast."""


@dataclass
class Pool:
	name: str
	queue_name: str
	priority: str = "Normal"
	max_concurrency: int = 0
	default_deadline_s: int = 0
	failure_policy: str = "Fail"
	retry_count: int = 0
	workspace_affinity: bool = False
	tenant_quota: dict = field(default_factory=dict)
	required_capabilities: list = field(default_factory=list)

	@property
	def queue(self) -> str:
		return self.queue_name + PRIORITY_SUFFIX.get(self.priority, "")


def load_pool(name: str | None) -> Pool | None:
	if not name or not frappe.db.exists("Runtime Pool", name):
		return None
	doc = frappe.get_cached_doc("Runtime Pool", name)
	if doc.disabled:
		return None
	quota = doc.tenant_quota
	if isinstance(quota, str):
		try:
			quota = json.loads(quota)
		except ValueError:
			quota = {}
	return Pool(
		name=doc.name,
		queue_name=doc.queue_name,
		priority=doc.priority or "Normal",
		max_concurrency=int(doc.max_concurrency or 0),
		default_deadline_s=int(doc.default_deadline_s or 0),
		failure_policy=doc.failure_policy or "Fail",
		retry_count=int(doc.retry_count or 0),
		workspace_affinity=bool(doc.workspace_affinity),
		tenant_quota=quota if isinstance(quota, dict) else {},
		required_capabilities=[r.capability for r in doc.required_capabilities or []],
	)


def resolve_pool(agent: str | None = None, profile: str | None = None) -> Pool | None:
	"""Pool for a run: agent override > execution profile > site default."""
	try:
		name = frappe.db.get_value("Agent", agent, "runtime_pool") if agent else None
		if not name:
			if not profile and agent:
				profile = frappe.db.get_value("Agent", agent, "execution_profile")
			name = frappe.db.get_value("Execution Profile", profile, "pool") if profile else None
		name = name or frappe.conf.get("huf_default_runtime_pool")
		return load_pool(name)
	except Exception as exc:  # routing must never break a run: fall back to today's behaviour
		frappe.logger("huf").warning(f"Pool resolution failed for agent {agent!r}: {exc!s}")
		return None


def admit_run(run_id: str, agent: str, owner: str | None = None) -> tuple[str, Pool | None]:
	"""Admission decision for a queued run about to execute.

	Returns ``(outcome, pool)``; ``(ADMITTED, None)`` when no pool applies.
	"""
	pool = resolve_pool(agent)
	if not pool:
		return admission.ADMITTED, None
	owner = owner or frappe.db.get_value("Agent Run", run_id, "owner") or "Guest"
	try:
		roles = set(frappe.get_roles(owner))
	except Exception:
		roles = set()
	try:
		outcome = admission.try_admit(pool, run_id, owner, roles)
	except Exception as exc:  # admission store down: fail OPEN so runs are never lost
		frappe.logger("huf").warning(f"Admission unavailable for pool {pool.name}: {exc!s}")
		return admission.ADMITTED, None
	if outcome == admission.WAIT:
		_set_wait(run_id, pool.name)
	return outcome, pool


def _set_wait(run_id, pool_name):
	try:
		frappe.cache().set(WAIT_KEY.format(run_id=run_id), pool_name, ex=3600)
	except Exception:
		pass


def queue_reason(run_id: str) -> str | None:
	"""Why a Queued run is waiting (``pool:<name> at capacity``), or None."""
	try:
		v = frappe.cache().get(WAIT_KEY.format(run_id=run_id))
	except Exception:
		return None
	if isinstance(v, bytes):
		v = v.decode()
	return f"pool:{v} at capacity" if v else None


def quota_error(pool: Pool) -> str:
	return f"Tenant quota exceeded for runtime pool {pool.name}"


def pool_status() -> list[dict]:
	rows = []
	for p in frappe.get_all("Runtime Pool", filters={"disabled": 0}, pluck="name"):
		pool = load_pool(p)
		if pool:
			active = admission.active_runs(pool.name)
			rows.append({
				"pool": pool.name, "queue": pool.queue, "priority": pool.priority,
				"max_concurrency": pool.max_concurrency, "active": len(active),
				"failure_policy": pool.failure_policy,
			})
	return rows


def wake_waiting(pool_name: str, limit: int = 3):
	"""After a pooled run ends, re-drain conversations of the oldest Queued runs of its agents."""
	from huf.ai.agent.integration import _enqueue_drain

	agents = frappe.get_all("Agent", filters={"runtime_pool": pool_name}, pluck="name")
	if not agents:
		return
	rows = frappe.get_all(
		"Agent Run", filters={"status": "Queued", "agent": ["in", agents]},
		fields=["conversation"], order_by="creation asc", limit_page_length=limit,
	)
	for conv in {r.conversation for r in rows}:
		_enqueue_drain(conv)
