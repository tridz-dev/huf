"""Finalising an Agent Tool Call must tolerate results holding datetime/Decimal values.

Run with:
	python -m unittest huf.ai.tools.tests.test_call_telemetry_serialization  (frappe-free, uses mocks)
"""

import datetime
import decimal
import json
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.tools.call_telemetry import finalize_tool_call_telemetry
from huf.ai.tools.invocation import ToolResult


class TestFinalizeSerialization(unittest.TestCase):
	def test_datetime_and_decimal_results_are_normalised_before_save(self):
		doc = MagicMock()
		captured = {}
		doc.update.side_effect = lambda values: captured.update(values)
		result = {
			"success": True,
			"result": {"creation": datetime.datetime(2026, 12, 9, 2, 30), "amount": decimal.Decimal("1.5")},
		}
		with patch("huf.ai.observability.propagation.finish_tool_call"):
			finalize_tool_call_telemetry(doc, ToolResult(success=True, result=result))

		self.assertEqual(captured["status"], "Completed")
		# Must survive a strict json.dumps, which is what the JSON field does on save.
		json.dumps(captured["tool_result"])
		self.assertEqual(captured["tool_result"]["result"]["creation"], "2026-12-09 02:30:00")
		doc.save.assert_called_once()

	def test_circular_result_does_not_raise_and_still_saves(self):
		doc = MagicMock()
		captured = {}
		doc.update.side_effect = lambda values: captured.update(values)
		loop = {}
		loop["self"] = loop
		with patch("huf.ai.observability.propagation.finish_tool_call"):
			finalize_tool_call_telemetry(doc, ToolResult(success=True, result=loop))
		self.assertEqual(captured["status"], "Completed")
		self.assertIn("output", captured["tool_result"])
		doc.save.assert_called_once()

	def test_save_failure_is_logged_at_warning_not_raised(self):
		doc = MagicMock()
		doc.save.side_effect = RuntimeError("boom")
		with patch("huf.ai.observability.propagation.finish_tool_call"), patch(
			"huf.ai.tools.call_telemetry.logger"
		) as log, patch("huf.ai.tools.call_telemetry.frappe.log_error"):
			finalize_tool_call_telemetry(doc, ToolResult(success=True, result={"a": 1}))
		log.warning.assert_called_once()


if __name__ == "__main__":
	unittest.main()
