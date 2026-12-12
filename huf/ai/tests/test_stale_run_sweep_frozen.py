"""T0: stale-run / stale-tool-call selection in ``run_control`` with a frozen clock and in-memory rows.

No DB, network or LLM. Pins the thresholds and the reasons a Started run is NOT swept (the parked approval
must survive; a live stream must not be killed).
"""

import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai import run_control as rc

NOW = datetime(2026, 3, 1, 10, 0, 0)


def ago(minutes):
	return NOW - timedelta(minutes=minutes)


def run(name="R1", mode="stream", modified_ago=30, **kw):
	base = dict(name=name, conversation="C1", agent_orchestration=None, execution_mode=mode,
		modified=ago(modified_ago), lease_owner=None, lease_expires_at=None)
	base.update(kw)
	return SimpleNamespace(**base, get=lambda k, d=None, _b=base: _b.get(k, d))


class Base(unittest.TestCase):
	conf = {}

	def setUp(self):
		self.cache = MagicMock()
		self.cache.ttl.return_value = -1
		self.db = MagicMock()
		self.db.exists.return_value = False
		self.db.get_value.return_value = None
		self.rows = []
		ps = [
			patch.object(rc, "_cache", lambda: self.cache),
			patch.object(rc.frappe, "db", self.db, create=True),
			patch.object(rc.frappe, "conf", self.conf, create=True),
			patch.object(rc.frappe, "get_all", lambda *a, **k: list(self.rows)),
			patch("huf.ai.runtime.leases.enabled", lambda: False),
		]
		for p in ps:
			p.start()
			self.addCleanup(p.stop)


class TestThresholdConfig(Base):
	def test_defaults(self):
		self.assertEqual(rc.get_stale_run_minutes(), 15)
		self.assertEqual(rc.get_stale_run_minutes(background=True), 60)

	def test_garbage_and_zero_fall_back(self):
		for bad, want in (("abc", 15), (None, 15), (0, 15), (-5, 1), ("7", 7)):
			with patch.object(rc.frappe, "conf", {"huf_stale_run_minutes": bad}, create=True):
				self.assertEqual(rc.get_stale_run_minutes(), want, bad)

	def test_background_never_shorter_than_foreground(self):
		with patch.object(rc.frappe, "conf", {"huf_stale_run_minutes": 90, "huf_stale_run_minutes_background": 30}, create=True):
			self.assertEqual(rc.get_stale_run_minutes(background=True), 90)


class TestSkipReason(Base):
	fg, bg = ago(15), ago(60)

	def reason(self, r, alive=False):
		return rc._skip_reason(r, self.fg, self.bg, lambda n: alive)

	def test_orphaned_stream_run_is_stale(self):
		self.assertIsNone(self.reason(run()))

	def test_non_stream_within_background_window_is_kept(self):
		self.assertIn("non-stream", self.reason(run(mode="sync", modified_ago=30)))
		self.assertIsNone(self.reason(run(mode="sync", modified_ago=61)))

	def test_non_stream_exactly_at_background_cutoff_is_kept_boundary(self):
		self.assertIn("non-stream", self.reason(run(mode="queue", modified_ago=60)))

	def test_live_marker_protects(self):
		self.assertEqual(self.reason(run(), alive=True), "live-run marker present")

	def test_unfinished_child_protects(self):
		self.db.exists.return_value = True
		self.assertIn("child", self.reason(run()))

	def test_live_orchestration_protects(self):
		self.db.get_value.return_value = "Running"
		self.assertIn("orchestration", self.reason(run(agent_orchestration="O1")))
		self.db.get_value.return_value = "Cancelled"
		self.assertIsNone(self.reason(run(agent_orchestration="O1")))

	def test_conversation_lock_protects_only_with_positive_ttl(self):
		with patch("huf.ai.agent.integration._conversation_lock_key", lambda c: "k"):
			self.cache.ttl.return_value = 30
			self.assertIn("lock", self.reason(run()))
			self.cache.ttl.return_value = -1
			self.assertIsNone(self.reason(run()))
			self.cache.ttl.return_value = None
			self.assertIsNone(self.reason(run()))

	def test_recent_awaiting_approval_tool_call_protects(self):
		self.db.exists.side_effect = lambda dt, f=None: dt == "Agent Tool Call"
		self.assertIn("tool call", self.reason(run()))
		flt = self.db.exists.call_args[0][1]
		self.assertIn("Awaiting Approval", flt["status"][1])

	def test_lookup_errors_do_not_block_the_sweep(self):
		self.db.exists.side_effect = RuntimeError("db down")
		self.assertIsNone(self.reason(run()))

	def test_leased_run_belongs_to_lease_recovery(self):
		with patch("huf.ai.runtime.leases.enabled", lambda: True), patch("huf.ai.runtime.leases.lease_live", lambda r: False):
			self.assertIn("lease", self.reason(run(lease_owner="w1")))


class TestSelectStale(Base):
	def test_selects_only_unprotected_and_uses_frozen_now(self):
		self.rows = [run("A"), run("B", mode="sync", modified_ago=20), run("C")]
		self.assertEqual(rc.select_stale_runs(now=NOW, alive=lambda n: n == "C"), ["A"])

	def test_query_cutoff_is_now_minus_threshold(self):
		seen = {}
		def get_all(dt, filters=None, **k):
			seen.update(filters)
			return []
		with patch.object(rc.frappe, "get_all", get_all):
			rc.select_stale_runs(minutes=20, now=NOW)
		self.assertEqual(seen["status"], "Started")
		self.assertEqual(seen["modified"], ["<", ago(20)])

	def test_explain_run_reports_reason(self):
		row = SimpleNamespace(name="R1", status="Started", conversation="C1", agent_orchestration=None,
			execution_mode="stream", modified=ago(30))
		self.db.get_value.return_value = row
		self.assertEqual(rc.explain_run("R1", now=NOW, alive=lambda n: False), "stale: will be swept")
		self.assertIn("live-run", rc.explain_run("R1", now=NOW, alive=lambda n: True))
		row.modified = ago(5)
		self.assertIn("within the 15 min", rc.explain_run("R1", now=NOW))
		row.status = "Success"
		self.assertIn("status is Success", rc.explain_run("R1", now=NOW))
		self.db.get_value.return_value = None
		self.assertEqual(rc.explain_run("R1", now=NOW), "no such run")


class TestSweepStaleToolCalls(Base):
	def call(self, name, run_id, result=None):
		return SimpleNamespace(name=name, agent_run=run_id, tool_result=result)

	def test_fails_calls_of_terminal_or_missing_runs_only(self):
		status = {"RS": "Success", "RF": "Failed", "RA": "Started", "RQ": "Queued", "RG": None}
		self.db.get_value.side_effect = lambda dt, n, f: status[n]
		self.rows = [self.call(f"T-{k}", k) for k in status] + [self.call("T-none", None)]
		n = rc.sweep_stale_tool_calls(now=NOW)
		failed = {c.args[1] for c in self.db.set_value.call_args_list}
		self.assertEqual(failed, {"T-RS", "T-RF", "T-RG", "T-none"})
		self.assertEqual(n, 4)
		self.assertEqual(self.db.set_value.call_args[0][2]["error_message"], rc.STALE_RUN)

	def test_legacy_parked_payload_is_never_failed(self):
		self.rows = [self.call("T1", "RS", {"type": "confirmation_request", "state": "pending"})]
		self.db.get_value.return_value = "Success"
		self.assertEqual(rc.sweep_stale_tool_calls(now=NOW), 0)
		self.db.set_value.assert_not_called()

	def test_cutoff_and_statuses_in_query(self):
		seen = {}
		def get_all(dt, filters=None, **k):
			seen.update(filters)
			return []
		with patch.object(rc.frappe, "get_all", get_all):
			rc.sweep_stale_tool_calls(minutes=10, now=NOW)
		self.assertEqual(seen["status"], ["in", ["Started", "Queued"]])  # never Awaiting Approval
		self.assertEqual(seen["modified"], ["<", ago(10)])

	def test_query_failure_returns_zero(self):
		with patch.object(rc.frappe, "get_all", side_effect=RuntimeError):
			self.assertEqual(rc.sweep_stale_tool_calls(now=NOW), 0)

	def test_one_bad_row_does_not_abort_the_batch(self):
		self.db.get_value.return_value = "Success"
		self.db.set_value.side_effect = [RuntimeError("x"), None]
		self.rows = [self.call("T1", "R"), self.call("T2", "R")]
		self.assertEqual(rc.sweep_stale_tool_calls(now=NOW), 1)


class TestSweepStaleRuns(Base):
	def setUp(self):
		super().setUp()
		self.lock = MagicMock()
		self.lock.acquire.return_value = True
		self.cache.lock.return_value = self.lock
		self.marked = []
		for p in (
			patch.object(rc, "select_stale_runs", lambda minutes=None: ["A", "B"]),
			patch.object(rc, "mark_cancelled_tool_calls", lambda name, **k: self.marked.append((name, k["message"]))),
			patch.object(rc, "sweep_stale_tool_calls", lambda minutes=None: 0),
			patch("frappe.utils.now_datetime", lambda: NOW),
		):
			p.start()
			self.addCleanup(p.stop)

	def test_lock_held_elsewhere_means_no_work(self):
		self.lock.acquire.return_value = False
		self.assertEqual(rc.sweep_stale_runs(), [])
		self.db.sql.assert_not_called()

	def test_only_rows_the_guarded_update_flipped_are_cleaned(self):
		self.db._cursor.rowcount = 1
		self.assertEqual(rc.sweep_stale_runs(), ["A", "B"])
		self.assertEqual({m for _, m in self.marked}, {rc.STALE_RUN})
		self.db.commit.assert_called()
		self.lock.release.assert_called_once()

	def test_run_that_finished_meanwhile_is_not_touched(self):
		self.db._cursor.rowcount = 0
		self.assertEqual(rc.sweep_stale_runs(), [])
		self.assertEqual(self.marked, [])
		self.db.commit.assert_not_called()
		self.lock.release.assert_called_once()

	def test_sql_guard_only_updates_started(self):
		self.db._cursor.rowcount = 0
		rc.sweep_stale_runs()
		self.assertIn("status='Started'", self.db.sql.call_args[0][0])

	def test_failure_on_one_run_does_not_abort_and_lock_is_released(self):
		self.db._cursor.rowcount = 1
		self.db.sql.side_effect = [RuntimeError("x"), None]
		self.assertEqual(rc.sweep_stale_runs(), ["B"])
		self.lock.release.assert_called_once()

	def test_cache_without_locks_still_sweeps(self):
		self.cache.lock.side_effect = RuntimeError("no lock support")
		self.db._cursor.rowcount = 1
		self.assertEqual(rc.sweep_stale_runs(), ["A", "B"])


class TestCancelMarker(Base):
	def test_empty_run_id_is_not_cancelled(self):
		self.assertFalse(rc.is_run_cancelled(""))
		self.assertFalse(rc.is_run_cancelled(None))

	def test_marker_present_and_absent(self):
		self.cache.exists.return_value = 1
		self.assertTrue(rc.is_run_cancelled("R1"))
		self.cache.exists.assert_called_with("huf:run_cancel:R1")
		self.cache.exists.return_value = 0
		self.assertFalse(rc.is_run_cancelled("R1"))

	def test_redis_outage_fails_open(self):
		self.cache.exists.side_effect = ConnectionError("redis down")
		self.assertFalse(rc.is_run_cancelled("R1"))


if __name__ == "__main__":
	unittest.main()
