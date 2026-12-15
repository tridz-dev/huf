"""Connect API: permissions, connect flow, error mapping (client and frappe mocked)."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.huf_inference import api
from huf.ai.huf_inference.client import HufInferenceError

M = "huf.ai.huf_inference.api"
SYNC = {"created": ["a", "b"], "updated": ["c"], "enabled": [], "disabled": []}


class TestConnectApi(unittest.TestCase):
	def test_all_methods_require_system_manager(self):
		calls = {
			"request_otp": ("a@b.c",),
			"verify_and_connect": ("a@b.c", "123456"),
			"get_balance": (),
			"get_recharge_terms": (),
			"get_recharge_link": (10,),
			"create_recharge_order": (10,),
			"complete_mock_payment": ("order_1",),
			"get_payments": (),
			"get_usage": (),
			"disconnect": (),
		}
		for name, args in calls.items():
			with self.subTest(name), patch(f"{M}.frappe.only_for", side_effect=frappe.PermissionError) as only:
				with self.assertRaises(frappe.PermissionError):
					getattr(api, name)(*args)
				only.assert_called_once_with("System Manager")

	def test_request_otp_unauthenticated(self):
		with patch(f"{M}.frappe.only_for"), patch(f"{M}.frappe.db.exists", return_value=False), patch(
			f"{M}.HufInferenceClient.request_otp"
		) as req:
			self.assertEqual(api.request_otp("a@b.c"), {"sent": True})
			req.assert_called_once_with("a@b.c")

	def test_verify_creates_provider_and_syncs(self):
		doc = MagicMock()
		doc.get.return_value = None  # new doc
		client = MagicMock(base_url="https://inference.huf.ai")
		client.verify_otp.return_value = {"key": "huf_live_x"}
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._provider_doc", return_value=None), patch(
			f"{M}.frappe.new_doc", return_value=doc
		), patch(f"{M}._client", return_value=client), patch(f"{M}.sync_models", return_value=SYNC) as sync, patch(
			f"{M}.frappe.utils.get_url", return_value="https://s"
		), patch(f"{M}._provision_hub") as hub:
			out = api.verify_and_connect("a@b.c", "123456")
		values = doc.update.call_args.args[0]
		self.assertEqual(values["provider_brand"], "huf-inference")
		self.assertEqual(values["provider_mode"], "API")
		self.assertEqual(values["billing_mode"], "API")
		self.assertEqual(values["api_key"], "huf_live_x")
		self.assertEqual(values["api_base_url"], "https://inference.huf.ai")
		doc.insert.assert_called_once()
		sync.assert_called_once()
		hub.assert_called_once_with()
		self.assertEqual(out, {"connected": True, "models": 3})

	def test_verify_updates_existing_provider(self):
		doc = MagicMock()
		doc.get.return_value = "HUF Inference"
		client = MagicMock(base_url="https://inference.huf.ai")
		client.verify_otp.return_value = {"key": "k2"}
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._provider_doc", return_value=doc), patch(
			f"{M}._client", return_value=client
		), patch(f"{M}.sync_models", return_value=SYNC), patch(f"{M}.frappe.utils.get_url", return_value="u"), patch(
			f"{M}._provision_hub"
		):
			api.verify_and_connect("a@b.c", "1")
		doc.save.assert_called_once()
		doc.insert.assert_not_called()

	def test_hub_provisioning_failure_does_not_break_connect(self):
		with patch("huf.ai.app_seeding.hub_orchestrator.provision_hub_orchestrator", side_effect=RuntimeError), patch(
			f"{M}.frappe.log_error"
		) as log:
			api._provision_hub()
		log.assert_called_once()

	def test_bad_code_surfaces_gateway_error(self):
		client = MagicMock(base_url="x")
		client.verify_otp.side_effect = HufInferenceError("Invalid code", "invalid_code", 400)
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._client", return_value=client), patch(
			f"{M}.frappe.utils.get_url", return_value="u"
		), patch(f"{M}.frappe.throw", side_effect=frappe.ValidationError) as throw:
			with self.assertRaises(frappe.ValidationError):
				api.verify_and_connect("a@b.c", "000000")
		throw.assert_called_once_with("Invalid code", title="invalid_code")

	def test_balance_when_not_connected_is_not_an_error(self):
		client = MagicMock()
		client.key = None
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._client", return_value=client):
			self.assertEqual(api.get_balance(), {"connected": False})
		client.get_balance.assert_not_called()

	def test_balance_usage_recharge_delegate(self):
		client = MagicMock()
		client.get_balance.return_value = {"balance_usd_micros": 5}
		client.get_usage.return_value = {"rows": []}
		client.create_recharge_link.return_value = {"url": "https://pay"}
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._client", return_value=client):
			self.assertEqual(api.get_balance(), {"balance_usd_micros": 5})
			self.assertEqual(api.get_usage("2026-12-01", "2026-12-13", "model"), {"rows": []})
			self.assertEqual(api.get_recharge_link(25), {"url": "https://pay"})
		client.get_usage.assert_called_once_with("2026-12-01", "2026-12-13", "model")
		client.create_recharge_link.assert_called_once_with(25)

	def test_recharge_terms_use_the_unauthenticated_client(self):
		client = MagicMock()
		client.get_recharge_terms.return_value = {"fee_bps": 1}
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._client", return_value=client) as make:
			self.assertEqual(api.get_recharge_terms(), {"fee_bps": 1})
		make.assert_called_once_with(authed=False)

	def test_order_mock_pay_payments_delegate(self):
		client = MagicMock()
		order = {"order_id": "order_1", "amount": 1180, "mock": True}
		client.create_recharge_order.return_value = order
		client.complete_mock_payment.return_value = {"status": "paid"}
		client.get_payments.return_value = {"data": [{"order_id": "order_1"}]}
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._client", return_value=client):
			self.assertEqual(api.create_recharge_order(10), order)
			self.assertEqual(api.complete_mock_payment("order_1"), {"status": "paid"})
			self.assertEqual(api.get_payments(), {"data": [{"order_id": "order_1"}]})
		client.create_recharge_order.assert_called_once_with(10)
		client.complete_mock_payment.assert_called_once_with("order_1")

	def test_order_not_supported_surfaces_code(self):
		client = MagicMock()
		client.create_recharge_order.side_effect = HufInferenceError("nope", "not_supported", 404)
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._client", return_value=client), patch(
			f"{M}.frappe.throw", side_effect=frappe.ValidationError
		) as throw:
			with self.assertRaises(frappe.ValidationError):
				api.create_recharge_order(10)
		throw.assert_called_once_with("nope", title="not_supported")

	def test_balance_error_becomes_frappe_error(self):
		client = MagicMock()
		client.get_balance.side_effect = HufInferenceError("nope", "invalid_key", 401)
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._client", return_value=client), patch(
			f"{M}.frappe.throw", side_effect=frappe.ValidationError
		):
			with self.assertRaises(frappe.ValidationError):
				api.get_balance()

	def test_disconnect_clears_key(self):
		doc = MagicMock()
		with patch(f"{M}.frappe.only_for"), patch(f"{M}._provider_doc", return_value=doc):
			self.assertEqual(api.disconnect(), {"connected": False})
		self.assertEqual(doc.api_key, "")
		doc.save.assert_called_once()
