"""Tool calls parked for approval are Completed, not Failed, when their run ends (mocked; no DB)."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai import run_control as rc

PENDING = {"type": "confirmation_request", "id": "ATC-1", "state": "pending", "requires_confirmation": True}


def _row(name, result):
	values = {"tool_result": result, "tool": "ui_confirm_todo", "call_id": f"call-{name}"}
	return SimpleNamespace(name=name, get=lambda key, default=None: values.get(key, default))


class TestSettleParkedToolCalls(unittest.TestCase):
	def _run(self, rows):
		db = MagicMock()
		with (
			patch.object(rc.frappe, "get_all", return_value=rows, create=True),
			patch.object(rc.frappe, "db", db, create=True),
			patch("huf.ai.providers.litellm._publish_stream_tool_outcome") as publish,
		):
			count = rc.settle_parked_tool_calls("RUN-1")
		self.publish = publish
		return count, db

	def test_pending_confirmation_payload_stays_awaiting(self):
		count, db = self._run([_row("TC-1", PENDING)])
		self.assertEqual(count, 1)
		db.set_value.assert_called_once_with("Agent Tool Call", "TC-1", "status", "Awaiting Approval", update_modified=True)
		# the open chat is told the call is done, keyed by the model's call id
		self.publish.assert_called_once()
		self.assertEqual(self.publish.call_args.args[1], {"id": "call-TC-1"})

	def test_payload_wrapped_as_output_string_and_json_string_are_recognised(self):
		count, db = self._run([_row("TC-1", {"output": json.dumps(PENDING)}), _row("TC-2", json.dumps(PENDING))])
		self.assertEqual(count, 2)
		self.assertEqual(db.set_value.call_count, 2)

	def test_ordinary_started_call_is_left_for_the_failure_sweep(self):
		count, db = self._run([_row("TC-1", None), _row("TC-2", {"output": "still running"}), _row("TC-3", "not json")])
		self.assertEqual(count, 0)
		db.set_value.assert_not_called()

	def test_executed_confirmation_is_not_treated_as_parked(self):
		count, db = self._run([_row("TC-1", {**PENDING, "state": "executed"})])
		self.assertEqual(count, 0)
		db.set_value.assert_not_called()


	def test_chat_is_told_only_after_commit(self):
		self._run([_row("TC-1", PENDING)])
		self.assertTrue(self.publish.call_args.kwargs.get("after_commit"))


class TestFinishRunOrdering(unittest.TestCase):
	def test_guarded_finish_settles_parked_before_failure_sweep(self):
		import huf.ai.agent.integration as integ

		order = []
		db = MagicMock()
		db._cursor.rowcount = 1
		with (
			patch.object(integ.frappe, "db", db),
			patch.object(integ, "now_datetime", return_value="2026-12-08 00:00:00"),
			patch("huf.ai.run_control.settle_parked_tool_calls", side_effect=lambda *a, **k: order.append("settle")),
			patch("huf.ai.run_control.mark_cancelled_tool_calls", side_effect=lambda *a, **k: order.append("fail")),
		):
			self.assertTrue(integ._guarded_finish_started_run("RUN-1", "Success"))
		self.assertEqual(order, ["settle", "fail"])


if __name__ == "__main__":
	unittest.main()
