# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``whatsapp_broadcast_send_guard``: refuse / skip / defer verdicts, fail closed, and the runner wiring (start + batch)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.whatsapp.broadcast import runner, send_hooks

MOD = "huf.ai.whatsapp.tests.test_broadcast_send_hooks"
CALLS: list[dict] = []


def _none(**kw):
	CALLS.append(kw)
	return None


def _refuse(**kw):
	CALLS.append(kw)
	return {"refuse": "QUIET_HOURS"}


def _mixed(**kw):
	CALLS.append(kw)
	return {"skip": {"r1": "CONSENT", "zz": "not-a-row"}, "defer": {"r2": "2030-01-01 08:00:00", "r1": "x"}}


def _boom(**kw):
	raise RuntimeError("down")


def _bad(**kw):
	return "no"


class _hooks:
	"""Register handlers of this module (get_hooks + get_attr patched: no site needed)."""

	def __init__(self, *names):
		self.ps = [patch.object(send_hooks.frappe, "get_hooks", return_value=[f"{MOD}.{n}" for n in names]),
			patch.object(send_hooks.frappe, "get_attr", side_effect=lambda p: globals()[p.rsplit(".", 1)[1]])]

	def __enter__(self):
		for p in self.ps:
			p.start()

	def __exit__(self, *a):
		for p in self.ps:
			p.stop()


class TestAsk(unittest.TestCase):
	def setUp(self):
		CALLS.clear()

	def _ask(self, *names, rows=("r1", "r2", "r3"), phase="batch"):
		with _hooks(*names), patch.object(send_hooks.frappe, "log_error"):
			return send_hooks.ask("B1", "GW", phase, list(rows))

	def test_no_opinion_allows(self):
		self.assertEqual(self._ask("_none"), (None, {}, {}))
		self.assertEqual(CALLS[0], {"broadcast": "B1", "gateway": "GW", "phase": "batch", "rows": ["r1", "r2", "r3"]})

	def test_refuse_wins(self):
		self.assertEqual(self._ask("_mixed", "_refuse")[0], "QUIET_HOURS")

	def test_skip_and_defer_limited_to_asked_rows(self):
		code, skip, defer = self._ask("_mixed")
		self.assertIsNone(code)
		self.assertEqual(skip, {"r1": "CONSENT"})
		self.assertEqual(defer, {"r2": "2030-01-01 08:00:00"})  # r1 is skipped, so it is not also deferred

	def test_exception_and_bad_return_fail_closed(self):
		self.assertEqual(self._ask("_boom")[0], send_hooks.ERROR)
		self.assertEqual(self._ask("_bad")[0], send_hooks.ERROR)

	def test_check_batch_filters_rows(self):
		with _hooks("_mixed"), patch.object(send_hooks, "apply") as apply:
			held, rows = send_hooks.check_batch("B1", "GW", ["r1", "r2", "r3"])
		self.assertIsNone(held)
		self.assertEqual(rows, ["r3"])
		apply.assert_called_once()

	def test_check_batch_refusal_sends_nothing(self):
		with _hooks("_refuse"):
			self.assertEqual(send_hooks.check_batch("B1", "GW", ["r1"]), ("QUIET_HOURS", []))

	def test_check_start_refusal(self):
		with _hooks("_refuse"), patch.object(send_hooks, "pending_rows", return_value=["r1"]):
			self.assertEqual(send_hooks.check_start("B1", "GW", resuming=False), "QUIET_HOURS")
		self.assertEqual(CALLS[-1]["phase"], "start")

	def test_no_handlers_is_a_no_op(self):
		with patch.object(send_hooks.frappe, "get_hooks", return_value=[]), patch.object(send_hooks, "pending_rows") as pr:
			self.assertIsNone(send_hooks.check_start("B1", "GW", resuming=True))
		pr.assert_not_called()


class TestRunnerWiring(unittest.TestCase):
	def test_begin_raises_start_refused_on_guard_refusal(self):
		doc = MagicMock(status="Scheduled", gateway="GW")
		with patch.object(runner.frappe, "get_doc", return_value=doc), \
				patch.object(runner, "_user_can_write", return_value=True), \
				patch.object(runner, "_refresh_external_audiences"), \
				patch.object(runner, "_", side_effect=lambda m: m), \
				patch.object(runner.send_hooks, "check_start", return_value="KILL_SWITCH"), \
				patch.object(runner.broadcast_limits, "preview") as preview:
			with self.assertRaises(runner.StartRefused) as cm:
				runner._begin("B1", "u@x", allowed_from=("Scheduled",))
		self.assertEqual(cm.exception.code, "KILL_SWITCH")
		preview.assert_not_called()

	def test_tick_pauses_when_batch_is_held(self):
		doc = MagicMock(status="Running", gateway="GW", started_by="u@x")
		with patch.object(runner.frappe, "get_doc", return_value=doc), \
				patch.object(runner, "_user_can_write", return_value=True), \
				patch.object(runner.frappe, "session", MagicMock(user="u@x")), \
				patch.object(runner.frappe, "flags", MagicMock()), \
				patch.object(runner, "_status", return_value="Running"), \
				patch.object(runner, "_effective_mps", return_value=10), \
				patch.object(runner, "_held_ratio", return_value=(0.0, 0)), \
				patch.object(runner, "_due_rows", return_value=["r1"]), \
				patch.object(runner.send_hooks, "check_batch", return_value=("APP_DAILY_CAP", [])), \
				patch.object(runner, "pause") as pause, \
				patch.object(runner.broadcast_send, "send_one") as send_one:
			out = runner._tick_locked("B1", "k", "t", run_as="u@x")
		self.assertEqual(out["result"], "paused")
		self.assertEqual(out["reason"], "APP_DAILY_CAP")
		pause.assert_called_once_with("B1", "APP_DAILY_CAP")
		send_one.assert_not_called()


if __name__ == "__main__":
	unittest.main()
