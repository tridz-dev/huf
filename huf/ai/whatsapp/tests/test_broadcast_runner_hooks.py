# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Runner wiring of ``whatsapp_broadcast_send_guard`` (pure: frappe and the runner helpers are patched)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, call, patch

from huf.ai.whatsapp.broadcast import runner, send_hooks


def _tick(rows_seq, check_batch, **extra):
	doc = MagicMock(status="Running", gateway="GW", started_by="u@x")
	recount = MagicMock()
	db = MagicMock()
	frappe_get_doc = MagicMock(side_effect=[doc] + [MagicMock(recount=recount)] * 20)
	patches = [
		patch.object(runner.frappe, "get_doc", frappe_get_doc),
		patch.object(runner.frappe, "db", db),
		patch.object(runner, "_user_can_write", return_value=True),
		patch.object(runner.frappe, "session", MagicMock(user="u@x")),
		patch.object(runner.frappe, "flags", MagicMock(get=MagicMock(return_value=None))),
		patch.object(runner, "_status", return_value="Running"),
		patch.object(runner, "_effective_mps", return_value=10),
		patch.object(runner, "_held_ratio", return_value=(0.0, 0)),
		patch.object(runner, "_batch_size", return_value=5),
		patch.object(runner, "_due_rows", side_effect=rows_seq),
		patch.object(runner.send_hooks, "check_batch", side_effect=check_batch),
		patch.object(runner, "_heartbeat", return_value=True),
		patch.object(runner, "_complete_if_done", return_value=False),
		patch.object(runner, "_remaining", return_value=0),
		patch.object(runner, "_due_queued", return_value=False),
		patch.object(runner, "pause"),
		patch.object(runner.broadcast_send, "send_one", return_value="sent"),
	]
	started = [p.start() for p in patches]
	try:
		out = runner._tick_locked("B1", "k", "t", run_as="u@x")
	finally:
		for p in patches:
			p.stop()
	return out, {"db": db, "recount": recount, "pause": started[15], "send_one": started[16], "check_batch": started[10]}


class TestTickHooks(unittest.TestCase):
	def test_guard_hold_pauses_and_recounts(self):
		out, m = _tick([["r1", "r2"]], [("APP_DAILY_CAP", [])])
		self.assertEqual((out["result"], out["reason"]), ("paused", "APP_DAILY_CAP"))
		m["pause"].assert_called_once_with("B1", "APP_DAILY_CAP")
		m["recount"].assert_called_with(commit=True)
		m["send_one"].assert_not_called()

	def test_empty_filtered_batch_commits_and_continues(self):
		# batch 1 is fully skipped by the guard (nothing to send); the tick commits and reads the next batch
		out, m = _tick([["r1"], ["r2"], []], [(None, []), (None, ["r2"])])
		self.assertEqual(m["check_batch"].call_count, 2)
		m["db"].commit.assert_called()  # the guard's skips are committed, then the loop continues
		m["send_one"].assert_called_once_with("r2")
		self.assertEqual(out["sent"], 1)
		m["pause"].assert_not_called()


class TestBeginCommitsBeforeStart(unittest.TestCase):
	def test_guard_writes_are_committed_before_the_start_gate(self):
		order = MagicMock()
		doc = MagicMock(status="Scheduled", gateway="GW")
		db = MagicMock(transaction_writes=3)
		db.commit.side_effect = lambda: order.commit()
		stop = RuntimeError("stop after commit")
		with patch.object(runner.frappe, "get_doc", return_value=doc), \
				patch.object(runner.frappe, "db", db), \
				patch.object(runner, "_user_can_write", return_value=True), \
				patch.object(runner, "_refresh_external_audiences"), \
				patch.object(runner.send_hooks, "check_start", side_effect=lambda *a, **k: (order.check_start(), None)[1]), \
				patch.object(runner.broadcast_limits, "preview", side_effect=lambda *a, **k: (order.preview(), (_ for _ in ()).throw(stop))[1]):
			with self.assertRaises(RuntimeError):
				runner._begin("B1", "u@x", allowed_from=("Scheduled",))
		self.assertEqual([c[0] for c in order.mock_calls], ["check_start", "commit", "preview"])

	def test_no_commit_when_the_guard_wrote_nothing(self):
		doc = MagicMock(status="Scheduled", gateway="GW")
		db = MagicMock(transaction_writes=0)
		with patch.object(runner.frappe, "get_doc", return_value=doc), \
				patch.object(runner.frappe, "db", db), \
				patch.object(runner, "_user_can_write", return_value=True), \
				patch.object(runner, "_refresh_external_audiences"), \
				patch.object(runner.send_hooks, "check_start", return_value=None), \
				patch.object(runner.broadcast_limits, "preview", side_effect=RuntimeError("stop")):
			with self.assertRaises(RuntimeError):
				runner._begin("B1", "u@x", allowed_from=("Scheduled",))
		db.commit.assert_not_called()


class TestApplyGrouped(unittest.TestCase):
	def test_skips_and_defers_are_one_update_per_reason_or_time(self):
		skip = {f"s{i}": "CONSENT" for i in range(3)} | {"s9": "QUIET"}
		defer = {"d1": "T1", "d2": "T1", "d3": "T2", "s1": "T1"}  # s1 is skipped: never deferred
		with patch.object(send_hooks.frappe, "db") as db:
			send_hooks.apply("B1", skip, defer)
		self.assertEqual(db.sql.call_count, 4)  # 2 reasons + 2 times, not 4 + 3 row updates
		params = [c.args[1] for c in db.sql.call_args_list]
		self.assertIn(("CONSENT", ("s0", "s1", "s2"), "B1"), params)
		self.assertIn(("T1", ("d1", "d2"), "B1"), params)

	def test_large_group_is_chunked(self):
		with patch.object(send_hooks.frappe, "db") as db:
			send_hooks.apply("B1", {f"r{i}": "X" for i in range(1200)}, {})
		self.assertEqual(db.sql.call_count, 3)


if __name__ == "__main__":
	unittest.main()
