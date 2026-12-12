# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""T0 run-cap tests: dict-backed fake cache and fake Agent Run lookup (no DB, no redis).

python -m unittest huf.ai.external.tests.test_run_cap_fake_cache
"""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.external import limits
from huf.ai.external.capabilities import CapabilityError

USER = "a@example.com"
OTHER = "b@example.com"


class _Lock:
	def __init__(self, cache, name):
		self.cache, self.name = cache, name

	def acquire(self):
		if self.name in self.cache.held:
			return False
		self.cache.held.add(self.name)
		return True

	def release(self):
		self.cache.held.discard(self.name)


class FakeCache:
	"""Just the redis surface limits.py touches."""

	def __init__(self):
		self.store, self.ttl, self.held = {}, {}, set()

	def make_key(self, key):
		return f"site|{key}"

	def get(self, key):
		return self.store.get(key)

	def set(self, key, value, ex=None):
		self.store[key], self.ttl[key] = value, ex

	def incr(self, key):
		self.store[key] = int(self.store.get(key, 0)) + 1
		return self.store[key]

	def expire(self, key, seconds):
		self.ttl[key] = seconds

	def delete(self, key):
		self.store.pop(key, None)

	def lock(self, name, timeout=None, blocking_timeout=None):
		return _Lock(self, name)


class RunCapBase(unittest.TestCase):
	cap = 2

	def setUp(self):
		self.cache = FakeCache()
		self.active = set()  # names of Agent Runs with an active status
		self.db_rows = []  # what _recount would return
		self.recounts = []
		self.now = 1_000_000.0
		self.conf = {"huf_mcp_max_active_agent_runs_per_user": self.cap}
		fake_frappe = SimpleNamespace(
			cache=self.cache,
			conf=self.conf,
			get_all=lambda doctype, filters=None, pluck=None: [n for n in filters["name"][1] if n in self.active],
		)
		for p in (
			patch.object(limits, "frappe", fake_frappe),
			patch.object(limits.time, "time", lambda: self.now),
			patch.object(limits, "_recount", self._recount),
		):
			p.start()
			self.addCleanup(p.stop)

	def _recount(self, user):
		self.recounts.append(user)
		return list(self.db_rows)

	def saved(self, user=USER):
		raw = self.cache.get(limits._slot(user))
		return json.loads(raw) if raw else None

	def start(self, run_id, user=USER):
		token = limits.reserve_agent_run(user)
		self.active.add(run_id)
		limits.track_agent_run(user, run_id, token)
		return token


class TestReserveTrackRelease(RunCapBase):
	def test_cap_holds_then_finished_run_frees_slot(self):
		self.start("R1")
		self.start("R2")
		with self.assertRaises(CapabilityError) as ctx:
			limits.reserve_agent_run(USER)
		self.assertEqual(ctx.exception.code, "too_many_active_runs")
		self.active.discard("R1")
		limits.reserve_agent_run(USER)  # does not raise

	def test_cap_one(self):
		self.conf["huf_mcp_max_active_agent_runs_per_user"] = 1
		self.start("R1")
		with self.assertRaises(CapabilityError):
			limits.reserve_agent_run(USER)

	def test_refused_call_still_saves_pruned_list(self):
		self.start("R1")
		self.start("R2")
		self.active.discard("R1")
		self.start("R3")
		self.active.discard("R2")
		self.active.add("R3")
		self.start("R4")
		with self.assertRaises(CapabilityError):
			limits.reserve_agent_run(USER)
		self.assertEqual(self.saved(), ["R3", "R4"])

	def test_release_drops_only_the_token(self):
		self.start("R1")
		token = limits.reserve_agent_run(USER)
		self.assertEqual(len(self.saved()), 2)
		limits.release_agent_run(USER, token)
		self.assertEqual(self.saved(), ["R1"])

	def test_release_none_is_noop(self):
		self.start("R1")
		before = dict(self.cache.store)
		limits.release_agent_run(USER, None)
		self.assertEqual(self.cache.store, before)

	def test_track_without_run_id_only_drops_token(self):
		token = limits.reserve_agent_run(USER)
		limits.track_agent_run(USER, None, token)
		self.assertEqual(self.saved(), [])

	def test_track_keeps_last_50(self):
		ids = [f"R{i}" for i in range(60)]
		for i in ids:
			limits.track_agent_run(USER, i)
		self.assertEqual(self.saved(), ids[-50:])

	def test_per_user_isolation(self):
		self.start("R1")
		self.start("R2")
		limits.reserve_agent_run(OTHER)  # other user unaffected
		self.assertEqual(len(self.saved(OTHER)), 1)

	def test_slot_ttl_is_24h(self):
		self.start("R1")
		self.assertEqual(self.cache.ttl[limits._slot(USER)], 24 * 3600)

	def test_lock_released_after_refusal(self):
		self.start("R1")
		self.start("R2")
		for _ in range(3):
			with self.assertRaises(CapabilityError):
				limits.reserve_agent_run(USER)
		self.assertEqual(self.cache.held, set())

	def test_busy_lock_refuses_with_same_code(self):
		self.cache.held.add("huf:mcp-cap:agent-runs-lock:" + USER)
		with self.assertRaises(CapabilityError):
			limits.reserve_agent_run(USER)


class TestPendingExpiry(RunCapBase):
	def test_pending_alive_inside_ttl_blocks(self):
		limits.reserve_agent_run(USER)
		limits.reserve_agent_run(USER)
		self.now += limits._PENDING_TTL - 1
		with self.assertRaises(CapabilityError):
			limits.reserve_agent_run(USER)

	def test_pending_expires_at_ttl_boundary(self):
		limits.reserve_agent_run(USER)
		limits.reserve_agent_run(USER)
		self.now += limits._PENDING_TTL  # strict < : exactly TTL is expired
		limits.reserve_agent_run(USER)
		self.assertEqual(len(self.saved()), 1)

	def test_malformed_pending_entries_are_dropped(self):
		self.cache.set(limits._slot(USER), json.dumps(["pending:", "pending:abc:x", "pending"]))
		limits.reserve_agent_run(USER)
		self.assertEqual(len(self.saved()), 1)

	def test_unknown_run_id_dropped(self):
		self.cache.set(limits._slot(USER), json.dumps(["GHOST-1", "GHOST-2"]))
		limits.reserve_agent_run(USER)
		self.assertEqual(len(self.saved()), 1)


class TestFlushRecount(RunCapBase):
	def test_empty_cache_triggers_recount_and_counts_rows(self):
		self.db_rows = ["R1", "R2"]
		self.active.update(self.db_rows)
		with self.assertRaises(CapabilityError) as ctx:
			limits.reserve_agent_run(USER)
		self.assertEqual(ctx.exception.code, "too_many_active_runs")
		self.assertEqual(self.recounts, [USER])

	def test_present_cache_skips_recount(self):
		self.start("R1")
		self.assertEqual(self.recounts, [USER])  # only the first (cold) reserve
		limits.reserve_agent_run(USER)
		self.assertEqual(self.recounts, [USER])

	def test_flush_drops_pending_tokens(self):
		token = limits.reserve_agent_run(USER)
		self.cache.delete(limits._slot(USER))
		self.db_rows = []
		limits.track_agent_run(USER, "R1", token)  # token already lost: only run id recorded
		self.assertEqual(self.saved(), ["R1"])

	def test_recount_rows_that_finished_are_not_counted(self):
		self.db_rows = ["R1", "R2"]  # none active
		limits.reserve_agent_run(USER)
		self.assertEqual(len(self.saved()), 1)

	def test_cold_cache_is_per_user(self):
		self.db_rows = ["R1", "R2"]
		self.active.update(self.db_rows)
		with self.assertRaises(CapabilityError):
			limits.reserve_agent_run(USER)
		self.db_rows = []
		limits.reserve_agent_run(OTHER)
		self.assertEqual(self.recounts, [USER, OTHER])

	def test_corrupt_cache_value_treated_as_empty(self):
		self.cache.set(limits._slot(USER), "{not json")
		limits.reserve_agent_run(USER)
		self.assertEqual(len(self.saved()), 1)


class TestCapConfig(unittest.TestCase):
	def _cap(self, value):
		with patch.object(limits, "frappe", SimpleNamespace(conf={"huf_mcp_max_active_agent_runs_per_user": value})):
			return limits.max_active_agent_runs()

	def test_table(self):
		D = limits.DEFAULT_MAX_ACTIVE_AGENT_RUNS
		for value, expected in [("0", D), ("-3", D), ("abc", D), (None, D), (0, D), ("", D), (1, 1), ("5", 5), (2.0, 2), (True, 1)]:
			with self.subTest(value=value):
				self.assertEqual(self._cap(value), expected)

	def test_unset_key(self):
		with patch.object(limits, "frappe", SimpleNamespace(conf={})):
			self.assertEqual(limits.max_active_agent_runs(), limits.DEFAULT_MAX_ACTIVE_AGENT_RUNS)


class TestQuotaCounters(unittest.TestCase):
	def setUp(self):
		self.cache = FakeCache()
		p = patch.object(limits, "frappe", SimpleNamespace(cache=self.cache))
		p.start()
		self.addCleanup(p.stop)

	def _doc(self, per_hour, key="cap.x"):
		return SimpleNamespace(max_calls_per_hour=per_hour, capability_key=key)

	def test_quota_at_limit_ok_and_limit_plus_one_refused(self):
		doc = self._doc(3)
		for _ in range(3):
			limits.enforce_capability_quota(doc, USER)
		with self.assertRaises(CapabilityError):
			limits.enforce_capability_quota(doc, USER)

	def test_default_when_unset_or_zero(self):
		for unset in (0, None, ""):
			self.cache.store.clear()
			doc = self._doc(unset)
			self.cache.store[self.cache.make_key(f"huf:mcp-cap:rph:{USER}:cap.x")] = limits.DEFAULT_CALLS_PER_HOUR
			with self.assertRaises(CapabilityError):
				limits.enforce_capability_quota(doc, USER)

	def test_per_user_and_per_capability_keys(self):
		doc = self._doc(1)
		limits.enforce_capability_quota(doc, USER)
		limits.enforce_capability_quota(doc, OTHER)
		limits.enforce_capability_quota(self._doc(1, "cap.y"), USER)
		with self.assertRaises(CapabilityError):
			limits.enforce_capability_quota(doc, USER)

	def test_window_set_only_on_first_hit_and_expiry_resets(self):
		doc = self._doc(2)
		limits.enforce_capability_quota(doc, USER)
		key = self.cache.make_key(f"huf:mcp-cap:rph:{USER}:cap.x")
		self.assertEqual(self.cache.ttl[key], 3600)
		self.cache.ttl[key] = 17
		limits.enforce_capability_quota(doc, USER)
		self.assertEqual(self.cache.ttl[key], 17)  # not extended
		self.cache.delete(key)  # window expired
		limits.enforce_capability_quota(doc, USER)
		limits.enforce_capability_quota(doc, USER)

	def test_count_call_user_and_credential_windows(self):
		ctx = SimpleNamespace(user=USER, credential_id="cred1")
		for _ in range(limits.CALLS_PER_MINUTE):
			limits.count_call(ctx)
		with self.assertRaises(CapabilityError):
			limits.count_call(ctx)
		# a different user on the same credential trips the credential window
		with self.assertRaises(CapabilityError):
			limits.count_call(SimpleNamespace(user=OTHER, credential_id="cred1"))
		limits.count_call(SimpleNamespace(user=OTHER, credential_id="cred2"))

	def test_count_call_without_user_or_credential_never_limits(self):
		for _ in range(200):
			limits.count_call(SimpleNamespace())


if __name__ == "__main__":
	unittest.main()
