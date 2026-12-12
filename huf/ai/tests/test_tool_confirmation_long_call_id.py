"""Gemini 3 tool_call_ids exceed 140 chars. Run: bench run-tests --module huf.ai.tests.test_tool_confirmation_long_call_id"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import tool_confirmation as tc

LONG_ID = "call_" + "g" * 295  # 300 chars


class TestLongToolCallId(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_tool_call_id_field_is_not_length_limited(self):
		field = frappe.get_meta(tc.DOCTYPE).get_field("tool_call_id")
		self.assertEqual(field.fieldtype, "Small Text")

	def test_park_stores_300_char_call_id(self):
		self.assertEqual(len(LONG_ID), 300)
		with (
			patch.object(tc, "build_summary", return_value={"title": "t"}),
			patch("huf.ai.tool_confirmation.flow_publish.bind_request", side_effect=lambda t, a: a),
		):
			out = tc.park("qa_confirm_todo", {"a": 1}, tool_call_id=LONG_ID)
		self.assertEqual(frappe.db.get_value(tc.DOCTYPE, out["id"], "tool_call_id"), LONG_ID)
