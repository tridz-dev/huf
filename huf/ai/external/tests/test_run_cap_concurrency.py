# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Concurrency tests for the per-user active Agent run cap of the capability gateway.

Real redis (the bench cache) and real threads released together by a barrier; only the Agent Run
status lookup is replaced by an in-memory set of "live" run ids.

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_run_cap_concurrency
Environment: CAP_RACE_ROUNDS (default 15) repeats the race to make a lost race visible.
"""

import os
import threading
import time
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.external import limits
from huf.ai.external.capabilities import CapabilityError

CAP = 3
CALLERS = 12
ROUNDS = int(os.environ.get("CAP_RACE_ROUNDS", "15"))
USER = "cap-race-a@example.com"
OTHER = "cap-race-b@example.com"


class _Runs:
	"""Stands in for the Agent Run table: ``live`` holds run ids still Queued or Started."""

	def __init__(self):
		self.live: set[str] = set()
		self.seq = 0
		self.mutex = threading.Lock()
		self.real_get_all = frappe.get_all

	def new_id(self) -> str:
		with self.mutex:
			self.seq += 1
			return f"RUN-{self.seq}"

	def get_all(self, doctype, filters=None, pluck=None, **kw):
		if doctype != "Agent Run":  # frappe itself calls get_all (metadata); only Agent Run is stubbed
			return self.real_get_all(doctype, filters=filters, pluck=pluck, **kw)
		names = filters["name"][1]
		return [n for n in names if n in self.live]


def _try_start(runs: _Runs, user: str, sites_path: str, site: str, hold: float = 0.02):
	"""Mimic targets._run_agent: reserve, start a run, record it. Returns the run id or None if refused."""
	# A worker thread may start without a bound site; never tear down a binding it did not create.
	bound = bool(getattr(frappe.local, "site", None))
	if not bound:
		frappe.init(site=site, sites_path=sites_path)
		frappe.connect()  # a first call after a cache miss recounts from Agent Run rows
	try:
		try:
			token = limits.reserve_agent_run(user)
		except CapabilityError as e:
			if e.code != "too_many_active_runs":
				raise
			return None
		time.sleep(hold)  # the gap between the check and the run being recorded
		run_id = runs.new_id()
		runs.live.add(run_id)
		if token:
			limits.track_agent_run(user, run_id, token)
		else:
			limits.track_agent_run(user, run_id)
		return run_id
	finally:
		if not bound:
			frappe.destroy()


def _burst(runs, user, callers, sites_path, site):
	barrier = threading.Barrier(callers)
	out: list = []

	def worker():
		barrier.wait()
		out.append(_try_start(runs, user, sites_path, site))

	threads = [threading.Thread(target=worker) for _ in range(callers)]
	[t.start() for t in threads]
	[t.join(60) for t in threads]
	return out


class TestRunCapConcurrency(IntegrationTestCase):
	def setUp(self):
		self.site, self.sites_path = frappe.local.site, frappe.local.sites_path
		self.runs = _Runs()
		self._patches = [
			patch.object(limits.frappe, "get_all", side_effect=self.runs.get_all),
			patch.dict(frappe.conf, {"huf_mcp_max_active_agent_runs_per_user": CAP}),
		]
		[p.start() for p in self._patches]
		self.addCleanup(lambda: [p.stop() for p in self._patches])
		self._clear()
		self.addCleanup(self._clear)

	def _clear(self):
		for u in (USER, OTHER):
			frappe.cache.delete(limits._slot(u))

	def _burst(self, user=USER, callers=CALLERS):
		return _burst(self.runs, user, callers, self.sites_path, self.site)

	def test_exactly_cap_succeed_under_simultaneous_calls(self):
		results = []
		for _ in range(ROUNDS):
			self.runs.live.clear()
			self._clear()
			ok = [r for r in self._burst() if r]
			results.append(len(ok))
		print(f"CAP_RACE cap={CAP} callers={CALLERS} rounds={ROUNDS} successes_per_round={results}")
		self.assertEqual(results, [CAP] * ROUNDS)

	def test_other_users_are_unaffected(self):
		self.assertEqual(len([r for r in self._burst(USER) if r]), CAP)
		ok_b = [r for r in self._burst(OTHER) if r]
		self.assertEqual(len(ok_b), CAP)

	def test_slot_freed_when_run_finishes(self):
		ok = [r for r in self._burst() if r]
		self.assertEqual(len(ok), CAP)
		self.assertIsNone(_try_start(self.runs, USER, self.sites_path, self.site))
		self.runs.live.discard(ok[0])
		self.assertIsNotNone(_try_start(self.runs, USER, self.sites_path, self.site))

	def test_slot_freed_when_run_fails_to_start(self):
		if not hasattr(limits, "release_agent_run"):
			self.skipTest("release_agent_run not available")
		tokens = [limits.reserve_agent_run(USER) for _ in range(CAP)]
		with self.assertRaises(CapabilityError):
			limits.reserve_agent_run(USER)
		limits.release_agent_run(USER, tokens[0])
		limits.reserve_agent_run(USER)  # the failed start gave its slot back

	def test_stale_ids_expire(self):
		frappe.cache.set(
			limits._slot(USER), '["GONE-1", "GONE-2", "GONE-3"]'
		)  # runs no longer Queued/Started
		ok = [r for r in self._burst() if r]
		self.assertEqual(len(ok), CAP)

	def test_stale_reservation_expires(self):
		if not hasattr(limits, "release_agent_run"):
			self.skipTest("reservations only exist with the atomic cap")
		for _ in range(CAP):
			limits.reserve_agent_run(USER)  # never tracked nor released (worker died)
		with self.assertRaises(CapabilityError):
			limits.reserve_agent_run(USER)
		with patch.object(limits.time, "time", return_value=time.time() + limits._PENDING_TTL + 5):
			limits.reserve_agent_run(USER)

	def test_cap_zero_unset_or_invalid_uses_default(self):
		for conf in (
			{"huf_mcp_max_active_agent_runs_per_user": 0},
			{"huf_mcp_max_active_agent_runs_per_user": -2},
			{},
		):
			with patch.dict(frappe.conf, conf):
				if not conf:
					frappe.conf.pop("huf_mcp_max_active_agent_runs_per_user", None)
				self.assertEqual(limits.max_active_agent_runs(), limits.DEFAULT_MAX_ACTIVE_AGENT_RUNS)
