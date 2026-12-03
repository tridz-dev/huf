"""Runner protocol: claim, lease renew and cancel poll."""

from __future__ import annotations

import time

import frappe
from frappe.utils import now_datetime

from huf.ai.runtime import leases, runners

from .core import (
	LeaseFenced,
	MAX_CLAIM_BATCH,
	MAX_CLAIM_WAIT_S,
	PROTOCOL,
	_audit,
	_get_json,
	_k,
	_token_exp,
	check_lease,
	is_runner_pool,
	lease_key,
	lease_ttl,
	mint_lease_token,
	owner_for,
)
from .events import (
	_reset_seq,
)


# --------------------------------------------------------------------------
# Claim
# --------------------------------------------------------------------------


def _candidates(pool_name: str, limit: int = 50) -> list[dict]:
	"""Oldest Queued runs of the pool's agents; one per conversation, none behind a live run."""
	from huf.ai.runtime.pools import resolve_pool

	rows = frappe.get_all(
		"Agent Run",
		filters={"status": "Queued"},
		fields=["name", "agent", "conversation", "owner"],
		order_by="creation asc",
		limit_page_length=limit,
	)
	agent_pool: dict = {}
	seen_conv: set = set()
	out = []
	for r in rows:
		if r.agent not in agent_pool:
			p = resolve_pool(r.agent)
			agent_pool[r.agent] = p.name if p else None
		if agent_pool[r.agent] != pool_name or r.conversation in seen_conv:
			continue
		seen_conv.add(r.conversation)
		if r.conversation and frappe.db.exists(
			"Agent Run", {"conversation": r.conversation, "status": "Started"}
		):
			continue
		out.append(r)
	return out


def _try_claim(ctx: runners.AuthContext, row) -> dict | None:
	from huf.ai.agent.integration import _guarded_fail_queued_run, _guarded_start_queued_run
	from huf.ai.run_control import CANCELLED_BY_USER, is_run_cancelled
	from huf.ai.runtime import admission
	from huf.ai.runtime.pools import admit_run, quota_error

	if is_run_cancelled(row.name):
		_guarded_fail_queued_run(row.name, CANCELLED_BY_USER)
		return None
	outcome, pool = admit_run(row.name, row.agent, row.owner)
	if outcome == admission.WAIT:
		return None
	if outcome == admission.QUOTA:
		_guarded_fail_queued_run(row.name, quota_error(pool))
		return None
	owner = owner_for(ctx.runner)
	ttl = lease_ttl()
	attempt = leases.begin_attempt(row.name, pool, owner=owner, ttl=ttl)
	if not attempt or not _guarded_start_queued_run(row.name):
		if pool:
			admission.release(pool.name, row.name, row.owner or "Guest")
		leases.release(row.name, owner)
		return None
	frappe.db.set_value("Agent Run", row.name, "start_time", now_datetime(), update_modified=False)
	frappe.db.commit()
	exp = frappe.db.get_value("Agent Run", row.name, "lease_expires_at")
	return _job(ctx, row.name, attempt, exp)


def _job(ctx, run_id: str, attempt: int, lease_expires_at) -> dict:
	from huf.ai.runtime.core.manifest import sign
	from huf.ai.runtime.manifest_builder import build_manifest, signing_keys

	lease_key()  # ensures the site encryption_key exists before deriving manifest keys
	keys = signing_keys()
	kid = max(keys)
	manifest = build_manifest(run_id, attempt)
	envelope = sign(manifest, keys[kid], kid, ctx.runner, ttl_s=lease_ttl() * 10)
	exp = _token_exp(lease_expires_at)
	ckpt = _get_json(_k("ckpt", run_id))
	_reset_seq(run_id, attempt)
	_audit("claim", ctx, run_id, attempt=attempt)
	return {
		"run_id": run_id,
		"attempt": attempt,
		"lease_token": mint_lease_token(lease_key(), run_id, attempt, ctx.runner, exp),
		"lease_expires_at": exp,
		"manifest": envelope,
		"checkpoint": ckpt,
		"protocol": PROTOCOL,
	}


def claim_job(ctx: runners.AuthContext, max_jobs=1, wait_s=0) -> dict:
	"""Claim up to ``max_jobs`` Queued runs of the runner's pool; long-polls up to 10 s."""
	if not is_runner_pool(ctx.pool):
		return {"jobs": [], "reason": "pool is not runner-target", "protocol": PROTOCOL}
	max_jobs = min(max(int(max_jobs or 1), 1), MAX_CLAIM_BATCH)
	deadline = time.monotonic() + min(max(float(wait_s or 0), 0.0), MAX_CLAIM_WAIT_S)
	jobs: list = []
	while True:
		for row in _candidates(ctx.pool):
			job = _try_claim(ctx, row)
			if job:
				jobs.append(job)
				if len(jobs) >= max_jobs:
					break
		if jobs or time.monotonic() >= deadline:
			break
		frappe.db.rollback()  # fresh snapshot for the next poll
		time.sleep(1)
	return {"jobs": jobs, "protocol": PROTOCOL}


# --------------------------------------------------------------------------
# Lease renew / state (cancel poll)
# --------------------------------------------------------------------------


def _cancel_requested(run_id: str) -> bool:
	from huf.ai.run_control import is_run_cancelled

	return is_run_cancelled(run_id)


def renew_lease(ctx: runners.AuthContext, run_id: str, lease_token: str) -> dict:
	row = check_lease(ctx, run_id, lease_token)
	if not leases.renew(run_id, owner_for(ctx.runner), ttl=lease_ttl()):
		raise LeaseFenced("lease lost")
	exp = _token_exp(frappe.db.get_value("Agent Run", run_id, "lease_expires_at"))
	return {
		"lease_token": mint_lease_token(lease_key(), run_id, int(row.attempt), ctx.runner, exp),
		"lease_expires_at": exp,
		"cancel_requested": _cancel_requested(run_id),
	}


def lease_state(ctx: runners.AuthContext, run_id: str, lease_token: str) -> dict:
	"""Cancel poll: the runner stops and completes as Failed when ``cancel_requested``."""
	row = check_lease(ctx, run_id, lease_token)
	return {
		"status": row.status,
		"attempt": int(row.attempt),
		"lease_expires_at": _token_exp(row.lease_expires_at),
		"cancel_requested": _cancel_requested(run_id),
	}
