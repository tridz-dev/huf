# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Direct-mode template store: create, list, sync and status updates against the fake Graph API, no frappe_whatsapp."""

from __future__ import annotations

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.whatsapp.setup import token_check
from huf.ai.whatsapp.templates_direct import ops, store
from huf.testing import fake_graph_server as fake

GW = "td-direct-gw"


class _Base(IntegrationTestCase):
	__test__ = False
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.server = fake.FakeGraphServer().start()

	@classmethod
	def tearDownClass(cls):
		cls.server.stop()
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		self._clean()
		frappe.get_doc({"doctype": "Gateway", "gateway_name": GW, "provider": "WhatsApp", "is_enabled": 0}).insert(ignore_permissions=True)
		creds = {
			"token": self.server.token, "app_secret": "", "app_id": self.server.app_id, "phone_id": self.server.phone_id,
			"waba_id": self.server.waba_id, "base": f"{self.server.url}/{self.server.version}",
		}
		p = patch.object(token_check, "resolve_credentials", return_value=creds)
		p.start()
		self.addCleanup(p.stop)
		self.addCleanup(self._clean)
		self.server.templates.clear()

	def _clean(self):
		frappe.db.rollback()
		frappe.db.delete("Huf WhatsApp Template", {"gateway": GW})
		if frappe.db.exists("Gateway", GW):
			frappe.delete_doc("Gateway", GW, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _payload(self, **over):
		return {"template_name": "td_order_update", "category": "UTILITY", "language_code": "en_US",
			"template": "Hi {{1}}, order {{2}} shipped.", "sample_values": "Sam,A100", **over}




class TestTemplatesDirect(_Base):
	def test_create_pushes_to_meta_and_records_without_the_bridge(self):
		result = ops.create(GW, self._payload())
		self.assertTrue(result["success"], result)
		self.assertEqual(result["status"], "PENDING")
		self.assertIn(("td_order_update", "en_US"), self.server.templates)
		row = frappe.get_doc("Huf WhatsApp Template", result["record"])
		self.assertEqual((row.gateway, row.template_name, row.language, row.created_via), (GW, "td_order_update", "en_US", "Huf"))
		self.assertEqual(row.template_id, result["id"])
		self.assertIn("order {{2}} shipped", row.body)

	def test_create_twice_is_refused_locally(self):
		self.assertTrue(ops.create(GW, self._payload())["success"])
		again = ops.create(GW, self._payload())
		self.assertEqual((again["success"], again["error"]), (False, "create_failed"))
		self.assertEqual(len(self.server.templates), 1)

	def test_validation_errors_never_reach_meta(self):
		result = ops.create(GW, self._payload(template="Hi {{1}}", sample_values=""))
		self.assertEqual(result["error"], "validation_failed")
		self.assertEqual(self.server.templates, {})
		self.assertEqual(store.rows(GW), [])

	def test_a_meta_refusal_leaves_no_record(self):
		self.server.token_revoked = True
		try:
			result = ops.create(GW, self._payload())
		finally:
			self.server.token_revoked = False
		self.assertFalse(result["success"])
		self.assertNotIn(self.server.token, str(result))
		self.assertEqual(store.rows(GW), [])

	def test_sync_imports_then_updates_and_list_filters(self):
		ops.create(GW, self._payload())
		self.server.approve("td_order_update", "en_US")
		self.server.templates[("td_other", "ar")] = {
			"id": "900000000000999", "name": "td_other", "language": "ar", "category": "MARKETING", "status": "APPROVED",
			"spec": {}, "components": [{"type": "BODY", "text": "مرحبا"}], "edit_times": [],
		}
		result = ops.sync(GW)
		self.assertEqual((result["seen"], result["imported"], result["updated"]), (2, 1, 1))
		approved = ops.list_templates(GW, status="approved")["templates"]
		self.assertEqual(sorted(r["template_name"] for r in approved), ["td_order_update", "td_other"])
		self.assertEqual(ops.list_templates(GW, name="td_other")["templates"][0]["body"], "مرحبا")
		self.assertEqual(ops.sync(GW)["imported"], 0)

	def test_status_webhook_updates_the_stored_row_by_meta_id(self):
		result = ops.create(GW, self._payload())
		payload = self.server.set_template_status("td_order_update", "REJECTED", "en_US")
		value = payload["entry"][0]["changes"][0]["value"]
		update = {"kind": "status", "waba_id": self.server.waba_id, **value}
		self.assertEqual(ops.apply_webhook_update(update), result["record"])
		self.assertEqual(frappe.db.get_value("Huf WhatsApp Template", result["record"], "status"), "REJECTED")

	def test_a_webhook_for_an_unknown_template_is_ignored(self):
		self.assertIsNone(ops.apply_webhook_update({"kind": "status", "message_template_id": "1", "event": "APPROVED"}))

	def test_unknown_or_non_whatsapp_gateway(self):
		self.assertEqual(ops.sync("nope")["error"], "gateway_not_found")
		self.assertEqual(ops.list_templates("nope")["error"], "gateway_not_found")

	def test_whitelisted_methods_round_trip(self):
		from huf.ai.whatsapp.templates_direct import api

		made = api.create_gateway_template(GW, frappe.as_json(self._payload()))
		self.assertTrue(made["success"], made)
		self.assertEqual([r["template_name"] for r in api.list_gateway_templates(GW)["templates"]], ["td_order_update"])
		self.assertEqual(api.sync_gateway_templates(GW)["seen"], 1)
		with self.assertRaises(frappe.ValidationError):
			api.create_gateway_template(GW, "[1]")


class TestTemplateLibrary(_Base):
	def _lib(self, **over):
		return {"template_name": "td_delivery", "language_code": "en_US", "library_template_name": "delivery_update_1",
			"library_template_button_inputs": [{"type": "URL", "url": {"base_url": "https://www.example.com/{{1}}", "url_suffix_example": "https://www.example.com/A100"}}], **over}

	def test_browse_filters_and_stores_nothing(self):
		found = ops.browse_library(GW, {"usecase": "PAYMENT_DUE_REMINDER"})["templates"]
		self.assertEqual([t["name"] for t in found], ["payment_due_1"])
		self.assertEqual(len(ops.browse_library(GW, {"search": "order"})["templates"]), 1)
		self.assertEqual(store.rows(GW), [])
		last = [r for r in self.server.requests if r["path"].endswith("message_template_library")][-1]
		self.assertEqual(last["method"], "GET")

	def test_create_from_library_sends_no_components_and_records_what_meta_made(self):
		result = ops.create(GW, self._lib())
		self.assertTrue(result["success"], result)
		self.assertEqual((result["status"], result["library_template_name"]), ("APPROVED", "delivery_update_1"))
		post = [r for r in self.server.requests if r["method"] == "POST" and r["path"].endswith("message_templates")][-1]
		body = json.loads(post["raw"])
		self.assertEqual(body["library_template_name"], "delivery_update_1")
		self.assertNotIn("components", body)
		row = frappe.get_doc("Huf WhatsApp Template", result["record"])
		self.assertIn("will arrive on {{2}}", row.body)
		self.assertEqual(row.library_template_name, "delivery_update_1")
		self.assertEqual(frappe.parse_json(row.library_params), ["TEXT", "DATE"])

	def test_bad_inputs_never_reach_meta(self):
		cases = [
			self._lib(library_template_button_inputs=[]),  # the entry has a URL button
			self._lib(library_template_button_inputs=[{"type": "URL", "url": {"base_url": "ftp://x"}}]),
			self._lib(category="MARKETING"),
			self._lib(components=[{"type": "BODY", "text": "x"}]),
			self._lib(library_template_body_inputs={"code_expiration_minutes": 0}),
			self._lib(library_template_name=""),
		]
		before = len(self.server.requests)
		for payload in cases:
			self.assertEqual(ops.create(GW, payload)["error"], "validation_failed", payload)
		posts = [r for r in self.server.requests[before:] if r["method"] == "POST"]
		self.assertEqual(posts, [])

	def test_unknown_library_template(self):
		result = ops.create(GW, self._lib(library_template_name="nope_1"))
		self.assertEqual(result["error"], "library_template_not_found")
		self.assertEqual(store.rows(GW), [])

	def test_send_time_checks_by_type(self):
		from huf.ai.whatsapp.templates_direct import library

		pay = ["AMOUNT", "DATE"]
		self.assertEqual(library.check_parameters(pay, ["86.00", "2026-12-31"]), [])
		self.assertEqual(library.check_parameters(pay, ["1,086.50", "31 December 2026"]), [])
		self.assertEqual([e["code"] for e in library.check_parameters(pay, ["", "2026-12-31"])], ["blank_parameter"])
		self.assertEqual([e["code"] for e in library.check_parameters(pay, ["eighty", "tomorrow"])], ["bad_parameter"] * 2)
		self.assertEqual([e["code"] for e in library.check_parameters(pay, ["86.00"])], ["blank_parameter"])
		self.assertEqual(library.check_parameters(["TEXT"], {"a": "  "})[0]["code"], "blank_parameter")
		self.assertEqual(library.check_parameters(["EMAIL", "PHONE_NUMBER", "NUMBER"], ["a@b.co", "+971500000123", "12"]), [])
		self.assertEqual(library.check_parameters(None, []), [])

	def test_the_direct_adapter_refuses_a_bad_amount_before_graph(self):
		from huf.ai.whatsapp.templates_direct import library

		ops.create(GW, {**self._lib(template_name="td_pay", library_template_name="payment_due_1"), "library_template_button_inputs": []})
		self.assertEqual(library.library_param_errors(GW, "td_pay", "en_US", ["eighty", "2026-12-31"])[0]["code"], "bad_parameter")
		self.assertEqual(library.library_param_errors(GW, "td_pay", "en_US", ["86.00", "2026-12-31"]), [])
		self.assertEqual(library.library_param_errors(GW, "not_a_library_one", "en_US", [""]), [])
