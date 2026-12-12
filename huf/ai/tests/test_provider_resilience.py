# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""T0 tests for huf.ai.providers.resilience: jittered backoff and the opt-in circuit breaker.

Fake clock, fake cache, seeded RNG; no network, no LLM, no bench.
Run: PYTHONPATH=. python3 -m unittest huf.ai.tests.test_provider_resilience -v
"""

import unittest
from unittest.mock import patch

from huf.ai.providers import resilience as r


class FakeCache:
	def __init__(self):
		self.d = {}

	def get_value(self, key, **kwargs):
		return self.d.get(key)

	def set_value(self, key, val, expires_in_sec=None):
		self.d[key] = val

	def delete_value(self, key):
		self.d.pop(key, None)

	def make_key(self, key):
		return "k:" + key

	def set(self, key, val, ex=None, nx=False):
		if nx and key in self.d:
			return None
		self.d[key] = val
		return True

	def delete(self, key):
		self.d.pop(key, None)


class Clock:
	def __init__(self, t=1000.0):
		self.t = t

	def __call__(self):
		return self.t


class ConfMixin:
	def setUp(self):
		self.conf = {}
		p = patch.object(r, "_conf", side_effect=lambda name, default: self.conf.get(name, default))
		p.start()
		self.addCleanup(p.stop)
		self.clock = Clock()
		c = patch.object(r, "_clock", self.clock)
		c.start()
		self.addCleanup(c.stop)
		self.cache = FakeCache()


class TestBackoffDelay(ConfMixin, unittest.TestCase):
	def test_no_jitter_matches_legacy_schedule(self):
		self.assertEqual([r.backoff_delay(a, jitter=False) for a in range(8)], [1, 2, 4, 8, 16, 32, 60, 60])

	def test_equal_jitter_bounds(self):
		for a in range(8):
			base = min(2**a, 60)
			self.assertEqual(r.backoff_delay(a, rng=lambda: 0.0, jitter=True), base / 2)
			self.assertEqual(r.backoff_delay(a, rng=lambda: 1.0, jitter=True), base)

	def test_retry_after_is_a_floor_with_small_capped_extra(self):
		self.assertEqual(r.backoff_delay(0, 5, rng=lambda: 0.0, jitter=True), 5)
		self.assertAlmostEqual(r.backoff_delay(0, 5, rng=lambda: 1.0, jitter=True), 5.5)
		self.assertEqual(r.backoff_delay(0, 30, rng=lambda: 1.0, jitter=True), 31)
		self.assertEqual(r.backoff_delay(0, 500, rng=lambda: 1.0, jitter=True), 60)
		self.assertEqual(r.backoff_delay(3, 0, rng=lambda: 1.0, jitter=True), 0)

	def test_jitter_default_on_and_switchable(self):
		self.assertTrue(r.jitter_enabled())
		self.conf["huf_llm_retry_jitter"] = 0
		self.assertFalse(r.jitter_enabled())

	def test_max_attempts_default_and_clamp(self):
		self.assertEqual(r.max_attempts(), 5)
		self.conf["huf_llm_retry_max_attempts"] = 99
		self.assertEqual(r.max_attempts(), 8)
		self.conf["huf_llm_retry_max_attempts"] = 0
		self.assertEqual(r.max_attempts(), 1)
		self.conf["huf_llm_retry_max_attempts"] = "junk"
		self.assertEqual(r.max_attempts(), 5)


class TestParseRetryAfter(ConfMixin, unittest.TestCase):
	def test_seconds(self):
		self.assertEqual(r.parse_retry_after("7"), 7.0)
		self.assertEqual(r.parse_retry_after(3), 3.0)

	def test_http_date_uses_injected_clock(self):
		# Mon, 01 Jan 2024 00:00:30 GMT = 1704067230
		self.assertEqual(r.parse_retry_after("Mon, 01 Jan 2024 00:00:30 GMT", now=1704067200.0), 30.0)
		self.assertEqual(r.parse_retry_after("Mon, 01 Jan 2024 00:00:30 GMT", now=1704067300.0), 0.0)

	def test_unusable(self):
		for bad in (None, "", "soon", "-5"):
			self.assertIsNone(r.parse_retry_after(bad))


class TestBreaker(ConfMixin, unittest.TestCase):
	def fail(self, kind="server_error", provider="P", model="m"):
		return r.record_failure(provider, model, kind, cache=self.cache)

	def remaining(self, provider="P", model="m"):
		return r.remaining_open_seconds(provider, model, cache=self.cache)

	def test_off_by_default_never_opens(self):
		for _ in range(20):
			self.assertFalse(self.fail())
		self.assertEqual(self.remaining(), 0)
		self.assertEqual(self.cache.d, {})

	def test_opens_after_threshold_and_reports_remaining(self):
		self.conf["huf_llm_breaker_enabled"] = 1
		for _ in range(4):
			self.assertFalse(self.fail("rate_limited"))
		self.assertEqual(self.remaining(), 0)
		self.assertTrue(self.fail("timeout"))
		self.assertEqual(self.remaining(), 60)
		self.clock.t += 20
		self.assertEqual(self.remaining(), 40)

	def test_only_outage_kinds_count(self):
		self.conf["huf_llm_breaker_enabled"] = 1
		self.conf["huf_llm_breaker_threshold"] = 1
		for kind in ("auth", "bad_request", "model_not_found", "quota_exceeded", "unknown", "circuit_open"):
			self.assertFalse(self.fail(kind), kind)
		self.assertEqual(self.remaining(), 0)

	def test_success_resets_streak(self):
		self.conf["huf_llm_breaker_enabled"] = 1
		for _ in range(4):
			self.fail()
		r.record_success("P", "m", cache=self.cache)
		for _ in range(4):
			self.assertFalse(self.fail())
		self.assertEqual(self.remaining(), 0)

	def test_scoped_per_provider_and_model(self):
		self.conf["huf_llm_breaker_enabled"] = 1
		self.conf["huf_llm_breaker_threshold"] = 2
		self.fail()
		self.fail()
		self.assertGreater(self.remaining("P", "m"), 0)
		self.assertEqual(self.remaining("P", "other"), 0)
		self.assertEqual(self.remaining("Q", "m"), 0)

	def test_half_open_single_probe_then_close_or_reopen(self):
		self.conf["huf_llm_breaker_enabled"] = 1
		self.conf["huf_llm_breaker_threshold"] = 2
		self.fail()
		self.fail()
		self.clock.t += 61
		self.assertEqual(self.remaining(), 0)  # probe winner proceeds
		self.assertGreater(self.remaining(), 0)  # concurrent caller is refused
		self.assertTrue(self.fail())  # failed probe re-opens at once
		self.assertEqual(self.remaining(), 60)
		self.clock.t += 61
		self.assertEqual(self.remaining(), 0)
		r.record_success("P", "m", cache=self.cache)
		self.assertEqual(self.remaining(), 0)
		self.assertEqual(self.remaining(), 0)  # closed: everyone proceeds
		self.assertFalse(self.fail())

	def test_non_outage_failure_releases_probe_slot(self):
		self.conf["huf_llm_breaker_enabled"] = 1
		self.conf["huf_llm_breaker_threshold"] = 1
		self.fail()
		self.clock.t += 61
		self.assertEqual(self.remaining(), 0)  # probe claimed
		self.fail("auth")  # probe failed for an uncounted reason
		self.assertEqual(self.remaining(), 0)  # slot free again

	def test_cooldown_and_threshold_clamped(self):
		self.conf["huf_llm_breaker_enabled"] = 1
		self.conf["huf_llm_breaker_threshold"] = 0
		self.conf["huf_llm_breaker_cooldown_seconds"] = 1
		self.assertTrue(self.fail())
		self.assertEqual(self.remaining(), 5)

	def test_cache_errors_fail_open(self):
		self.conf["huf_llm_breaker_enabled"] = 1

		class Broken:
			def __getattr__(self, name):
				raise RuntimeError("redis down")

		self.assertEqual(r.remaining_open_seconds("P", "m", cache=Broken()), 0)
		self.assertFalse(r.record_failure("P", "m", "timeout", cache=Broken()))
		r.record_success("P", "m", cache=Broken())

	def test_message_is_curated(self):
		msg = r.circuit_open_message("Gemini", 42)
		self.assertIn("42 seconds", msg)
		self.assertIn('"Gemini"', msg)


if __name__ == "__main__":
	unittest.main()
