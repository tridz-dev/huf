# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A record rule on a Data Table fires: Data Tables are Huf-module DocTypes but hold the user's records."""

from __future__ import annotations

from unittest.mock import patch

import frappe

from huf.ai.flow import api as flow_api
from huf.ai.flow import triggers
from huf.ai.flow.tests.test_flow_wp11_security import WP11Base, _graph, _out
from huf.huf.doctype.huf_data_table import api as table_api

TABLE = "Docevt Orders"


def _trigger(doctype, event="after_insert"):
	return {"type": "trigger.doc-event", "config": {"doctype": doctype, "event": event}}


class TestDocEventDataTable(WP11Base):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Huf Data Table", {"table_name": TABLE}):
			table_api.create_data_table(TABLE, fields=[{"fieldname": "customer", "label": "Customer", "fieldtype": "Data"}])
			frappe.db.commit()
		self.doctype = f"HF {TABLE}"

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		name = frappe.db.get_value("Huf Data Table", {"table_name": TABLE})
		if name:
			table_api.delete_data_table(name)
			frappe.db.commit()
		super().tearDownClass()

	def _activate(self, doctype, event="after_insert"):
		flow_id = self._save(_graph([_out("d", "ok")], _trigger(doctype, event)), active=True)
		triggers.clear_trigger_cache()
		return flow_id

	def _insert_row(self):
		with patch("frappe.enqueue") as enqueue:
			frappe.get_doc({"doctype": self.doctype, "customer": f"{self.marker}"}).insert(ignore_permissions=True)
		return enqueue

	def test_not_skipped_as_recursion(self):
		self.assertFalse(triggers.is_recursion_skipped(self.doctype, "Huf"))
		self.assertTrue(triggers.is_recursion_skipped("Huf Data Table", "Huf"))
		self.assertTrue(triggers.is_recursion_skipped("Agent Flow Run", "Huf"))

	def test_new_row_starts_the_flow(self):
		flow_id = self._activate(self.doctype)
		enqueue = self._insert_row()
		mine = [c for c in enqueue.call_args_list if c.kwargs.get("flow_id") == flow_id]
		self.assertEqual(len(mine), 1)
		self.assertEqual(mine[0].kwargs["payload"]["_trigger"]["doctype"], self.doctype)

	def test_row_written_by_a_triggered_run_does_not_loop(self):
		flow_id = self._activate(self.doctype)
		frappe.flags.huf_flow_run_origin = True
		try:
			enqueue = self._insert_row()
		finally:
			frappe.flags.huf_flow_run_origin = False
		self.assertEqual([c for c in enqueue.call_args_list if c.kwargs.get("flow_id") == flow_id], [])

	def test_trigger_picker_offers_data_tables(self):
		names = {row["name"] for row in flow_api.get_trigger_doctypes()}
		self.assertIn(self.doctype, names)
		self.assertNotIn("Huf Data Table", names)
