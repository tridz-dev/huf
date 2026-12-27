# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``flows.publish_records``: publish flows whose document trigger is a Huf Data Table, nothing broader (Q-35)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import frappe

from huf.ai.flow import publish_guard as pg

TABLE = "HF Orders"


def _flow(*nodes):
	return {"nodes": list(nodes)}


def _doc_event(doctype):
	return {"id": "t", "type": "trigger.doc-event", "config": {"doctype": doctype, "event": "after_insert"}}


def _caps(*held):
	return patch("huf.permissions.has_capability", side_effect=lambda user, cap: cap in held)


def _tables(*names):
	return patch.object(pg, "is_data_table", side_effect=lambda d: d in names)


class TestPublishRecords(unittest.TestCase):
	def test_a_data_table_trigger_needs_only_the_records_capability(self):
		with _tables(TABLE):
			item = pg.sensitive_nodes(_flow(_doc_event(TABLE)))[0]
			self.assertEqual((item["label"], item["capability"]), (pg.DATA_TABLE_LABEL, pg.RECORDS_CAPABILITY))
			self.assertEqual(pg.sensitive_nodes(_flow(_doc_event("Sales Order")))[0]["capability"], pg.SENSITIVE_CAPABILITY)

	def test_the_records_capability_publishes_a_data_table_flow_but_not_another_doctype(self):
		with _tables(TABLE), _caps("flows.publish_records"):
			pg.check_can_publish(_flow(_doc_event(TABLE)), user="svc")
			with self.assertRaises(frappe.PermissionError):
				pg.check_can_publish(_flow(_doc_event("Sales Order")), user="svc")

	def test_chat_and_records_do_not_stand_in_for_each_other(self):
		chat_trigger = {"id": "c", "type": "trigger.whatsapp", "config": {"gateway": "g"}}
		with _tables(TABLE), _caps("flows.publish_records"), patch("huf.ai.flow.gateways.authority.check_gateway_authority"):
			with self.assertRaises(frappe.PermissionError):
				pg.check_can_publish(_flow(chat_trigger), user="svc")
		with _tables(TABLE), _caps("flows.publish_chat"):
			with self.assertRaises(frappe.PermissionError):
				pg.check_can_publish(_flow(_doc_event(TABLE)), user="svc")

	def test_a_web_request_still_needs_the_broad_capability(self):
		web = {"id": "w", "type": "tool.call", "config": {"tool_id": "http_request"}}
		with _caps("flows.publish_records", "flows.publish_chat"), self.assertRaises(frappe.PermissionError):
			pg.check_can_publish(_flow(web), user="svc")

	def test_the_broad_capability_implies_both_narrow_ones(self):
		with _tables(TABLE), _caps("flows.publish_sensitive"):
			self.assertTrue(pg.can_publish_records("u"))
			self.assertTrue(pg.can_publish_chat("u"))
			pg.check_can_publish(_flow(_doc_event(TABLE)), user="u")

	def test_a_flow_fires_only_while_its_owner_may_publish_it(self):
		with _tables(TABLE), _caps("flows.publish_records"):
			self.assertTrue(pg.owner_may_fire_doc_event("svc", TABLE))
			self.assertFalse(pg.owner_may_fire_doc_event("svc", "Sales Order"))
		with _tables(TABLE), _caps():
			self.assertFalse(pg.owner_may_fire_doc_event("svc", TABLE))

	def test_an_unchanged_data_table_trigger_stays_publishable_without_the_capability(self):
		with _tables(TABLE), _caps():
			pg.check_can_publish(_flow(_doc_event(TABLE)), previous_defn=_flow(_doc_event(TABLE)), user="u")
