"""T0 table-driven limits for the Hub delegate tool: real RunBudget, fake clock, no real sleeping."""

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from huf.ai import run_budget as rb
from huf.ai.tests.test_hub_delegate import CHILD_CONV, _Env, _Exceeded
from huf.ai.tools.hub import delegate

ROW = lambda status, response=None, err=None: {"status": status, "response": response, "error_message": err}  # noqa: E731


def real_budget(depth=0, cap=0.0, spent=0.0, max_depth=5):
	"""A real RunBudget whose frappe calls (settings read, throw) are faked."""

	def throw(msg, exc=Exception):
		raise _Exceeded(msg)

	budget = rb.RunBudget(datetime.now() + timedelta(hours=1), 10, depth, [], cap)
	budget.spend_so_far_usd = spent
	fake = SimpleNamespace(db=SimpleNamespace(get_single_value=lambda *a: max_depth), throw=throw)
	return budget, fake


class FakeClock:
	def __init__(self):
		self.t = 0.0

	def __call__(self):
		return self.t

	def sleep(self, seconds):
		self.t += seconds


def run_with(env, budget=None, clock=None, **kwargs):
	"""env.run() with an optional real budget and a fake monotonic clock that asyncio.sleep advances."""
	clock = clock or FakeClock()
	env.clock = clock

	def sleep_mock(*a, **k):
		m = AsyncMock(*a, **k)
		m.side_effect = clock.sleep
		return m

	patches = [
		patch.object(delegate.time, "monotonic", clock),
		patch("huf.ai.tests.test_hub_delegate.AsyncMock", sleep_mock),
	]
	if budget is not None:
		env.budget, fake = budget
		patches.append(patch.object(rb, "frappe", fake))
	for p in patches:
		p.start()
	try:
		return env.run(**kwargs)
	finally:
		for p in patches:
			p.stop()


class TestDepthBoundary(unittest.TestCase):
	def test_depth_below_at_above_limit(self):
		for depth, allowed in [(3, True), (4, True), (5, False), (6, False)]:
			with self.subTest(depth=depth):
				env = _Env()
				out = run_with(env, real_budget(depth=depth, max_depth=5))
				self.assertEqual(out["success"], allowed, out)
				self.assertEqual(env.run_agent_sync.called, allowed)
				if not allowed:
					self.assertIn("Recursion depth", out["error"])

	def test_unset_max_depth_defaults_to_five(self):
		for depth, allowed in [(4, True), (5, False)]:
			with self.subTest(depth=depth):
				env = _Env()
				out = run_with(env, real_budget(depth=depth, max_depth=0))
				self.assertEqual(out["success"], allowed)


class TestSpendBoundary(unittest.TestCase):
	def test_spend_exactly_at_cap_ok_above_refused_unlimited_zero(self):
		# estimate is 0.01 in _Env
		cases = [
			(0.0, 0.0, True),  # unlimited
			(1.0, 0.98, True),
			(1.0, 0.99, True),  # exactly at the cap: not over
			(1.0, 0.995, False),
			(1.0, 1.0, False),
			(0.005, 0.0, False),
		]
		for cap, spent, allowed in cases:
			with self.subTest(cap=cap, spent=spent):
				env = _Env()
				out = run_with(env, real_budget(cap=cap, spent=spent))
				self.assertEqual(out["success"], allowed, out)
				self.assertEqual(env.run_agent_sync.called, allowed)

	def test_refusal_is_before_any_child_start(self):
		env = _Env(run_immediately=1)
		run_with(env, real_budget(cap=0.001))
		env.frappe.enqueue.assert_not_called()
		env.run_agent_sync.assert_not_called()


class TestPollingWithFakeClock(unittest.TestCase):
	def _run(self, rows, **kw):
		env = _Env(run_rows=rows)
		out = run_with(env, **kw)
		return env, out, env.clock

	def test_poll_count_when_never_finishing_matches_cap(self):
		env, out, clock = self._run([ROW("Started")])
		self.assertEqual(out["status"], "Queued")
		polls = env.sleep.await_count
		self.assertEqual(polls, -(-delegate.WAIT_CAP_SECONDS // delegate.POLL_INTERVAL_SECONDS))
		self.assertGreaterEqual(clock.t, delegate.WAIT_CAP_SECONDS)
		self.assertLess(clock.t, delegate.WAIT_CAP_SECONDS + delegate.POLL_INTERVAL_SECONDS)

	def test_finishing_on_nth_poll_stops_polling(self):
		for n in (0, 1, 3):
			with self.subTest(n=n):
				rows = [ROW("Started")] * n + [ROW("Success", "ok")]
				env, out, _ = self._run(rows)
				self.assertEqual(out["result"], "ok")
				self.assertEqual(env.sleep.await_count, n)

	def test_unknown_status_such_as_cancelled_is_reported_as_queued_not_success(self):
		env, out, _ = self._run([ROW("Cancelled")])
		self.assertEqual(out["status"], "Queued")
		self.assertNotIn("result", out)

	def test_failed_without_message_gets_default_error(self):
		env, out, _ = self._run([ROW("Failed")])
		self.assertFalse(out["success"])
		self.assertTrue(out["error"])

	def test_success_with_empty_response_is_still_success(self):
		env, out, _ = self._run([ROW("Success", "")])
		self.assertTrue(out["success"])
		self.assertEqual(out["result"], "")

	def test_oversized_child_output_passes_through_unchanged(self):
		big = "x" * 1_000_000
		env, out, _ = self._run([ROW("Success", big)])
		self.assertEqual(len(out["result"]), 1_000_000)  # pin: no truncation in the tool


class TestTargetState(unittest.TestCase):
	def test_agent_disabled_after_selection_is_refused(self):
		env = _Env(disabled=1)
		out = run_with(env)
		self.assertFalse(out["success"])
		env.run_agent_sync.assert_not_called()

	def test_empty_or_none_target_name(self):
		for name in ("", None):
			with self.subTest(name=name):
				env = _Env(exists=False)
				out = run_with(env, target_agent_name=name)
				self.assertFalse(out["success"])
				self.assertIn("does not exist", out["error"])

	def test_exception_types_become_error_results(self):
		for exc in (ValueError("v"), KeyError("k"), PermissionError("p")):
			with self.subTest(exc=type(exc).__name__):
				env = _Env()
				env.run_agent_sync.side_effect = exc
				out = run_with(env)
				self.assertFalse(out["success"])

	def test_conversation_link_url_encoded(self):
		self.assertEqual(delegate._conversation_link("a b/c"), "/huf/chat/a%20b%2Fc")
		self.assertIsNone(delegate._conversation_link(None))
		self.assertEqual(delegate._conversation_link(CHILD_CONV), f"/huf/chat/{CHILD_CONV}")

	def test_run_immediately_child_is_enqueued_not_run_inline(self):
		env = _Env(run_immediately=1, run_rows=[ROW("Success", "ok")])
		out = run_with(env)
		self.assertTrue(out["success"])
		env.run_agent_sync.assert_not_called()
		env.frappe.enqueue.assert_called_once()


if __name__ == "__main__":
	unittest.main()
