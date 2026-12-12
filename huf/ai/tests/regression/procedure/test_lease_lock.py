# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Run lease: expiry, owner checks, heartbeat gap, site-scoped keys (R4 #2, #9)."""

from __future__ import annotations

import ast
import types
from pathlib import Path

import frappe
import pytest

from huf.ai.procedure import lock
from huf.ai.procedure.lock import (
	RUN_LOCK_TTL,
	ProcedureRunLock,
	acquire_run_lock,
	extend_run_lock,
	release_run_lock,
)

from ._fakes import FakeCache, block_network, install_cache


@pytest.fixture(autouse=True)
def _env(monkeypatch):
	block_network(monkeypatch)
	return install_cache(monkeypatch)


@pytest.fixture
def cache(_env) -> FakeCache:
	return _env


def test_second_acquire_refused_while_held(cache):
	assert acquire_run_lock("RUN-1")
	assert acquire_run_lock("RUN-1") is None


def test_distinct_runs_do_not_contend(cache):
	assert acquire_run_lock("RUN-1")
	assert acquire_run_lock("RUN-2")


def test_lease_expires_after_ttl_and_successor_can_acquire(cache):
	first = acquire_run_lock("RUN-1")
	cache.clock.advance(RUN_LOCK_TTL - 1)
	assert acquire_run_lock("RUN-1") is None
	cache.clock.advance(2)
	second = acquire_run_lock("RUN-1")
	assert second and second != first


def test_expired_owner_cannot_release_or_extend_successor(cache):
	prior = acquire_run_lock("RUN-1", ttl=5)
	cache.clock.advance(6)
	successor = acquire_run_lock("RUN-1", ttl=30)
	release_run_lock("RUN-1", prior)
	assert cache.get(lock._run_lock_key("RUN-1")) == successor
	extend_run_lock("RUN-1", prior, ttl=9999)
	assert cache.ttl(lock._run_lock_key("RUN-1")) <= 30


def test_owner_extend_pushes_expiry_out(cache):
	owner = acquire_run_lock("RUN-1", ttl=10)
	cache.clock.advance(8)
	extend_run_lock("RUN-1", owner, ttl=10)
	cache.clock.advance(8)
	assert acquire_run_lock("RUN-1") is None  # still held thanks to heartbeat


def test_context_manager_releases_even_when_body_raises(cache):
	with pytest.raises(RuntimeError):
		with ProcedureRunLock("RUN-1") as held:
			assert held.acquired
			raise RuntimeError("boom")
	assert acquire_run_lock("RUN-1")


def test_contender_reports_not_acquired_and_does_not_steal_on_exit(cache):
	with ProcedureRunLock("RUN-1") as first:
		with ProcedureRunLock("RUN-1") as contender:
			assert first.acquired and not contender.acquired
		assert acquire_run_lock("RUN-1") is None  # contender exit left first's lease alone


def test_release_and_extend_swallow_redis_errors(cache):
	owner = acquire_run_lock("RUN-1")
	cache.fail_eval = True
	release_run_lock("RUN-1", owner)  # must not raise
	extend_run_lock("RUN-1", owner)


def test_lock_keys_are_per_run(cache):
	assert lock._run_lock_key("A") != lock._run_lock_key("B")


@pytest.mark.xfail(
	strict=True, reason="BUG R4#2: extend_run_lock is never called by the runner; leases die at 600s mid-run"
)
def test_runner_heartbeats_its_lease():
	src = (Path(__file__).parents[3] / "graph" / "procedure_runtime.py").read_text()
	called = {
		n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
		for n in ast.walk(ast.parse(src))
		if isinstance(n, ast.Call)
	}
	assert "extend_run_lock" in called


@pytest.mark.xfail(
	strict=True, reason="BUG R4#9: lock key lacks a site prefix; sites sharing one redis collide"
)
def test_lock_key_is_site_scoped(monkeypatch):
	keys = []
	for site in ("a.example", "b.example"):
		monkeypatch.setattr(frappe, "local", types.SimpleNamespace(site=site, conf={"db_name": site}))
		keys.append(lock._run_lock_key("RUN-1"))
	assert keys[0] != keys[1]
