# Track-Item: det-edge-hunt
"""Draft discard retry, ordering, rate limit and reserved-marker edges (fake frappe, no DB)."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.tests.test_agent_form_api import _ValErr, _fake_frappe, _load


class _Deadlock(Exception):
	pass


def _mod():
	f = _fake_frappe()
	f.QueryDeadlockError = _Deadlock
	f.log_error = MagicMock()
	f.db.get_value.return_value = "draft_test"
	m = _load(f)
	return m, f


class TestDiscardRetry(unittest.TestCase):
	def _flaky(self, m, fails, exc=_Deadlock):
		calls = {"n": 0}

		def fake(run, conv):
			calls["n"] += 1
			if calls["n"] <= fails:
				raise exc("1020")

		m._discard_draft_records = fake
		return calls

	def test_retry_counts(self):
		for fails, ok, attempts in ((0, True, 1), (1, True, 2), (2, True, 3), (3, False, 3), (50, False, 3)):
			m, f = _mod()
			calls = self._flaky(m, fails)
			with patch.object(m.time, "sleep") as sl:
				self.assertIs(m._safe_discard_draft_records("R", "C"), ok, f"fails={fails}")
			self.assertEqual(calls["n"], attempts)
			self.assertEqual(f.log_error.call_count, 0 if ok else 1)
			self.assertEqual(f.db.rollback.call_count, min(fails, 3))
			if fails:
				# backoff grows linearly and the last failed attempt does not sleep
				self.assertEqual([c.args[0] for c in sl.call_args_list], [0.1, 0.2][: min(fails, 2)])

	def test_non_deadlock_error_is_not_retried_and_never_raises(self):
		m, f = _mod()
		calls = self._flaky(m, 99, exc=RuntimeError)
		self.assertFalse(m._safe_discard_draft_records("R", "C"))
		self.assertEqual(calls["n"], 1)
		self.assertEqual(f.log_error.call_count, 1)

	def test_rollback_and_log_failures_are_swallowed(self):
		m, f = _mod()
		f.db.rollback.side_effect = RuntimeError("conn lost")
		f.log_error.side_effect = RuntimeError("log broke")
		self._flaky(m, 99)
		with patch.object(m.time, "sleep"):
			self.assertFalse(m._safe_discard_draft_records("R", "C"))

	def test_no_deadlock_class_on_frappe_still_works(self):
		f = _fake_frappe()
		f.log_error = MagicMock()
		m = _load(f)
		m._discard_draft_records = MagicMock(side_effect=RuntimeError("x"))
		self.assertFalse(m._safe_discard_draft_records("R", "C"))
		m._discard_draft_records = MagicMock()
		self.assertTrue(m._safe_discard_draft_records("R", "C"))

	def test_log_message_names_run_and_conversation(self):
		m, f = _mod()
		m._log_discard_failure("RUN-9", "CONV-9")
		kw = f.log_error.call_args.kwargs
		self.assertIn("RUN-9", kw["message"])
		self.assertIn("CONV-9", kw["message"])


class TestDiscardOrdering(unittest.TestCase):
	def _record(self, run="R", conv="C", channel="draft_test", existing=None):
		m, f = _mod()
		f.db.get_value.return_value = channel
		log = []

		def get_all(dt, filters=None, pluck=None, **kw):
			if dt == "Agent Run" and filters and "conversation" in filters:
				return ["RUN-A", "RUN-B"]
			return (existing or {}).get(dt, [f"{dt}-2", f"{dt}-1"])

		f.get_all.side_effect = get_all
		f.db.delete.side_effect = lambda dt, flt: log.append((dt, flt["name"][1]))
		m._discard_draft_records(run, conv)
		return log

	def test_pending_confirmations_removed_before_their_run(self):
		order = [dt for dt, _ in self._record()]
		self.assertLess(order.index("Agent Tool Confirmation"), order.index("Agent Run"))
		self.assertLess(order.index("Agent Tool Call"), order.index("Agent Run"))

	def test_names_sorted_for_stable_lock_order(self):
		for dt, names in self._record():
			self.assertEqual(names, sorted(names), dt)

	def test_non_draft_conversation_spared_and_empty_sets_skip_delete(self):
		log = self._record(run=None, conv="C", channel="web")
		self.assertEqual(log, [])
		log = self._record(existing={}, run="R", conv=None)
		self.assertTrue(all(dt != "Agent Conversation" for dt, _ in log))
		m, f = _mod()
		f.get_all.return_value = []
		m._discard_draft_records("R", None)
		f.db.delete.assert_not_called()

	def test_no_args_is_a_noop(self):
		m, f = _mod()
		m._discard_draft_records(None, None)
		f.db.delete.assert_not_called()

	def test_interleaved_discards_each_complete_independently(self):
		m, f = _mod()
		deleted = []
		f.get_all.return_value = ["x"]
		f.db.delete.side_effect = lambda dt, flt: deleted.append(dt)
		self.assertTrue(m._safe_discard_draft_records("R1", "C1"))
		n = len(deleted)
		self.assertTrue(m._safe_discard_draft_records("R2", "C2"))
		self.assertEqual(len(deleted), 2 * n)


class TestRateLimitAndMarkers(unittest.TestCase):
	def _hit(self, count, ttl=30):
		m, f = _mod()
		f.cache.incrby.return_value = count
		f.cache.ttl.return_value = ttl
		return m, f

	def test_boundary_10_ok_11_blocked(self):
		for n in range(1, 11):
			m, f = self._hit(n)
			m._check_draft_rate_limit()
		for n in (11, 12, 10_000):
			m, f = self._hit(n)
			with self.assertRaises(_ValErr):
				m._check_draft_rate_limit()

	def test_ttl_set_on_first_hit_and_when_missing(self):
		m, f = self._hit(1, ttl=55)
		m._check_draft_rate_limit()
		f.cache.expire.assert_called_once()
		for ttl in (-1, None):
			m, f = self._hit(4, ttl=ttl)
			m._check_draft_rate_limit()
			f.cache.expire.assert_called_once()
		m, f = self._hit(4, ttl=20)
		m._check_draft_rate_limit()
		f.cache.expire.assert_not_called()

	def test_counter_key_is_per_user(self):
		m, f = _mod()
		f.cache.make_key.side_effect = lambda k: k
		f.cache.ttl.return_value = 5
		f.session.user = "a@x.com"
		m._check_draft_rate_limit()
		f.session.user = "b@x.com"
		m._check_draft_rate_limit()
		keys = {c.args[0] for c in f.cache.incrby.call_args_list}
		self.assertEqual(len(keys), 2)

	def test_two_interleaved_users_do_not_share_budget(self):
		m, f = _mod()
		counts = {}
		f.cache.make_key.side_effect = lambda k: k
		f.cache.incrby.side_effect = lambda k, n: counts.__setitem__(k, counts.get(k, 0) + n) or counts[k]
		f.cache.ttl.return_value = 5
		for i in range(10):
			for u in ("a@x.com", "b@x.com"):
				f.session.user = u
				m._check_draft_rate_limit()
		f.session.user = "a@x.com"
		with self.assertRaises(_ValErr):
			m._check_draft_rate_limit()

	def test_reserved_markers(self):
		m, _ = _mod()
		for kind, chan in (("draft_test", None), ("eval", None), (None, "draft_test"), (None, "eval"), ("draft_test", "eval")):
			with self.assertRaises(_ValErr):
				m.reject_reserved_run_markers(kind, chan)
		# near-miss spellings are NOT reserved today (exact match); documents the contract
		for kind, chan in ((None, None), ("", ""), ("run", "web"), ("Draft_Test", None), (" draft_test", None),
						   ("draft_test ", None), (None, "DRAFT_TEST"), ("eval2", "evaluation")):
			m.reject_reserved_run_markers(kind, chan)


if __name__ == "__main__":
	unittest.main()
