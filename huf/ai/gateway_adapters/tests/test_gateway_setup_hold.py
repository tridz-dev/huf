"""A gateway that a config apply is still creating answers 503 + Retry-After, so the sender retries (Q-48)."""

import uuid
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import gateway_webhook
from huf.ai.gateway_parts import setup_hold
from huf.api.v1.config import engine
from huf.api.v1.config.schemas import Manifest


class _Response:
	def __init__(self):
		self.http_status_code = 200


def _request(method, name):
	return SimpleNamespace(method=method, args={"gateway_name": name})


class TestSetupHold(IntegrationTestCase):
	def setUp(self):
		self.name = f"hold-{uuid.uuid4().hex[:8]}"
		self.addCleanup(setup_hold.release, [self.name])

	def test_hold_and_release(self):
		self.assertFalse(setup_hold.is_held(self.name))
		with self.assertRaises(RuntimeError), setup_hold.holding([self.name, ""]):
			self.assertTrue(setup_hold.is_held(self.name))
			raise RuntimeError("apply failed")
		self.assertFalse(setup_hold.is_held(self.name))  # released even when the apply raised

	def test_post_to_a_held_gateway_is_503_with_retry_after_and_get_is_not_held(self):
		setup_hold.hold([self.name])
		headers = {}
		with (
			patch.object(frappe, "request", _request("POST", self.name), create=True),
			patch.object(frappe.local, "response", _Response(), create=True),
			patch.object(frappe.local, "response_headers", headers, create=True),
			patch("huf.ai.gateway_service.ingest_gateway_event") as ingest,
		):
			result = gateway_webhook.handle_gateway_webhook()
			self.assertEqual(frappe.local.response.http_status_code, 503)
		self.assertEqual(headers.get("Retry-After"), str(setup_hold.RETRY_AFTER_SECONDS))
		self.assertFalse(result["success"])
		ingest.assert_not_called()
		with patch.object(frappe, "request", _request("GET", self.name), create=True):
			self.assertIsNone(setup_hold.held_response(self.name))

	def test_an_unheld_unknown_gateway_is_still_404(self):
		with (
			patch.object(frappe, "request", _request("POST", self.name), create=True),
			patch.object(frappe.local, "response", _Response(), create=True),
		):
			result = gateway_webhook.handle_gateway_webhook()
			self.assertEqual(frappe.local.response.http_status_code, 404)
		self.assertEqual(result["error"], "Unknown gateway")


class TestApplyHoldsNewGateways(IntegrationTestCase):
	def test_only_gateways_the_apply_creates_are_held_and_only_while_it_runs(self):
		new = f"hold-new-{uuid.uuid4().hex[:8]}"
		existing = f"hold-old-{uuid.uuid4().hex[:8]}"
		frappe.get_doc({"doctype": "Gateway", "gateway_name": existing, "provider": "Telegram", "is_enabled": 0,
			"direct_policy": "Pairing"}).insert(ignore_permissions=True)
		manifests = [
			Manifest("WhatsAppGateway", new, {}),
			Manifest("WhatsAppGateway", existing, {}),
			Manifest("Skill", f"hold-skill-{uuid.uuid4().hex[:6]}", {}),
		]
		self.assertEqual(engine._new_inbound_names(manifests), [new])
		seen = {}

		def fake_apply(*args, **kwargs):
			seen["new"], seen["existing"] = setup_hold.is_held(new), setup_hold.is_held(existing)
			return {"ok": True}

		with patch.object(engine, "_apply", side_effect=fake_apply):
			engine.apply(manifests)
		self.assertEqual(seen, {"new": True, "existing": False})
		self.assertFalse(setup_hold.is_held(new))
