# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``WhatsAppForm`` config kind against the fake Graph API, in direct mode (no frappe_whatsapp bridge needed)."""

from __future__ import annotations

import copy
import unittest
import unittest.mock

import frappe

from huf.ai.service_access import service_users
from huf.ai.whatsapp.tests.test_whatsapp_fake_graph import FakeGraphCase
from huf.api.v1.config import engine, kind_schemas, schemas
from huf.api.v1.config.options import PlanOptions

NAME = "cfgform_address"
DEFINITION = {
	"version": "7.0",
	"screens": [
		{"id": "ADDRESS", "title": "Pickup address", "terminal": True, "success": True,
		 "layout": {"type": "SingleColumnLayout", "children": [{"type": "TextInput", "name": "building", "label": "Building", "required": True},
			{"type": "Footer", "label": "Done", "on-click-action": {"name": "complete", "payload": {"building": "${form.building}"}}}]}},
	],
}


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


def _manifest(gateway, name=NAME, definition=None, **spec):
	body = {"gateway": gateway, "categories": ["APPOINTMENT_BOOKING"], "definition": copy.deepcopy(definition or DEFINITION), **spec}
	return {"apiVersion": "huf.dev/v1", "kind": "WhatsAppForm", "metadata": {"name": name}, "spec": body}


class TestKindShape(unittest.TestCase):
	def test_registered_external_and_schema(self):
		from huf.api.v1.config.appliers import get_applier

		self.assertTrue(get_applier("WhatsAppForm").external)
		props = kind_schemas.kind_schema("WhatsAppForm")["properties"]["spec"]["properties"]
		for key in ("gateway", "categories", "definition", "publish", "version"):
			self.assertIn(key, props)
		for bad in ({"definition": []}, {"categories": ["NOPE"]}, {"publish": "yes"}, {"version": 0}, {"bogus": 1}, {"gateway": ""}):
			with self.assertRaises(Exception, msg=str(bad)):
				engine.validate_manifests(_parse({**_manifest("g"), "spec": {**_manifest("g")["spec"], **bad}}))


class TestWhatsAppFormKind(FakeGraphCase):
	MODE = "direct"

	def setUp(self):
		super().setUp()
		self.server.flows.clear()
		settings = frappe.get_doc("Integration Settings", self.direct_gateway.integration_settings)
		settings.append("credentials", {"key": "business_account_id", "value": self.server.waba_id})
		settings.save(ignore_permissions=True)
		self.gw = self.direct_gateway.name
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		for dt, filt in (("Huf Config Resource", {"resource_name": ["like", "cfgform%"]}), ("Huf Config Revision", {"bundle": ["like", "cfgform/%"]})):
			for name in frappe.get_all(dt, filters=filt, pluck="name"):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)

	def _plan(self, *manifests, **opts):
		return engine.plan(_parse(*manifests), PlanOptions(**opts), save=False)

	def _apply(self, *manifests, **opts):
		return engine.apply(_parse(*manifests), opts=PlanOptions(**opts))

	def _flow_posts(self):
		return len([r for r in self.server.requests if r["method"] == "POST" and r["path"].endswith("/flows")])

	def test_plan_checks_the_shape_with_pointers_and_makes_no_graph_call(self):
		broken = copy.deepcopy(DEFINITION)
		broken["screens"][0]["id"] = "bad id"
		broken["routing_model"] = {"ADDRESS": ["NOWHERE"]}
		del broken["version"]
		before = len(self.server.requests)
		item = self._plan(_manifest(self.gw, definition=broken))["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertEqual({i["path"] for i in item["issues"]}, {"/spec/definition/version", "/spec/definition/screens/0/id", "/spec/definition/routing_model/ADDRESS"})
		self.assertEqual(len(self.server.requests), before)
		self.assertEqual(self._plan(_manifest(self.gw, name="Bad-Name"))["items"][0]["action"], "error")
		self.assertEqual(self._plan(_manifest(self.gw))["items"][0]["action"], "create")
		self.assertEqual(len(self.server.requests), before)

	def test_plan_also_refuses_what_metas_validator_would(self):
		"""No Footer, a terminal Footer that navigates, a long label, another layout: errors with pointers before any Graph call."""
		broken = copy.deepcopy(DEFINITION)
		children = broken["screens"][0]["layout"]["children"]
		footer = next(c for c in children if c["type"] == "Footer")
		children.remove(footer)
		before = len(self.server.requests)
		item = self._plan(_manifest(self.gw, definition=broken))["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertIn(("/spec/definition/screens/0/layout/children", "form.no_footer"), {(i["path"], i["code"]) for i in item["issues"]})
		broken["screens"][0]["layout"]["children"] = [*children, {**footer, "label": "x" * 40, "on-click-action": {"name": "navigate", "next": {"type": "screen", "name": "X"}, "payload": {}}}]
		broken["screens"][0]["terminal"] = True
		broken["screens"][0]["layout"]["type"] = "Grid"
		codes = {i["code"] for i in self._plan(_manifest(self.gw, definition=broken))["items"][0]["issues"]}
		self.assertLessEqual({"form.layout_type", "form.label_too_long", "form.terminal_footer"}, codes)
		self.assertEqual(len(self.server.requests), before)

	def test_a_form_with_its_footer_inside_the_form_plans_and_applies(self):
		"""Meta's own examples (and every WhatFlow form) put the inputs and the Footer inside a ``Form`` (Q-30)."""
		nested = copy.deepcopy(DEFINITION)
		nested["screens"][0]["layout"]["children"] = [{"type": "Form", "name": "form", "children": nested["screens"][0]["layout"]["children"]}]
		item = self._plan(_manifest(self.gw, definition=nested))["items"][0]
		self.assertEqual((item["action"], item.get("issues") or []), ("create", []))
		self.assertTrue(self._apply(_manifest(self.gw, definition=nested))["applied"])

	def test_create_upload_and_publish_then_reapply_is_a_noop(self):
		res = self._apply(_manifest(self.gw, publish=True))
		self.assertTrue(res["applied"], res)
		flow = next(iter(self.server.flows.values()))
		self.assertEqual((flow["name"], flow["status"]), (NAME, "PUBLISHED"))
		self.assertEqual(flow["json"]["screens"][0]["id"], "ADDRESS")
		row = frappe.db.get_value("WhatsApp Flow Cache", {"gateway": self.gw, "flow_id": flow["id"]}, ["flow_name", "status"], as_dict=True)
		self.assertEqual((row.flow_name, row.status), (NAME, "PUBLISHED"))
		self.assertEqual(self._plan(_manifest(self.gw, publish=True))["summary"]["noop"], 1)
		before = len(self.server.requests)
		self.assertTrue(self._apply(_manifest(self.gw, publish=True))["applied"])
		self.assertEqual(len(self.server.requests), before)  # a no-op apply makes no Graph call at all

	def test_a_draft_is_updated_in_place_and_published_later(self):
		self.assertTrue(self._apply(_manifest(self.gw))["applied"])
		flow = next(iter(self.server.flows.values()))
		self.assertEqual(flow["status"], "DRAFT")
		changed = copy.deepcopy(DEFINITION)
		changed["screens"][0]["title"] = "Where should we collect?"
		item = self._plan(_manifest(self.gw, definition=changed))["items"][0]
		self.assertEqual((item["action"], item["changes"][0]["field"]), ("update", "definition"))
		self.assertTrue(self._apply(_manifest(self.gw, definition=changed))["applied"])
		self.assertEqual(len(self.server.flows), 1)
		self.assertEqual(flow["json"]["screens"][0]["title"], "Where should we collect?")
		self.assertEqual(self._plan(_manifest(self.gw, definition=changed))["summary"]["noop"], 1)
		publish = self._plan(_manifest(self.gw, definition=changed, publish=True))["items"][0]
		self.assertEqual([c["field"] for c in publish["changes"]], ["status"])
		self.assertTrue(self._apply(_manifest(self.gw, definition=changed, publish=True))["applied"])
		self.assertEqual(flow["status"], "PUBLISHED")

	def test_meta_validation_errors_keep_the_form_a_draft_and_fail_the_item(self):
		broken = copy.deepcopy(DEFINITION)
		broken["screens"][0]["id"] = "Screen 1"  # passes the pointer check? no: it fails there too, so use a layout Meta refuses
		broken["screens"][0]["id"] = "ADDRESS"
		broken["screens"].append({"id": "SECOND", "layout": {"type": "SingleColumnLayout", "children": [{"type": "Footer", "label": "Next", "on-click-action": {"name": "complete", "payload": {}}}]}})
		broken["routing_model"] = {"ADDRESS": ["SECOND"], "SECOND": []}
		self.assertEqual(self._plan(_manifest(self.gw, definition=broken, publish=True))["items"][0]["action"], "create")  # the shape is fine
		self.server.flows.clear()
		original = self.server.flows
		with unittest.mock.patch("huf.testing.graph_fakes.flows.validation_errors", return_value=[{"error": "INVALID_PROPERTY", "message": "layout is invalid"}]):
			res = self._apply(_manifest(self.gw, definition=broken, publish=True))
		item = res["items"][0]
		self.assertFalse(res["applied"])
		self.assertEqual((item["status"], item["error"]["code"]), ("failed", "form_validation_failed"))
		self.assertEqual([f["status"] for f in original.values()], ["DRAFT"])  # never published
		# the retry adopts the draft instead of creating a second flow
		res = self._apply(_manifest(self.gw, definition=DEFINITION, publish=True))
		self.assertTrue(res["applied"], res)
		self.assertEqual(len(self.server.flows), 1)
		self.assertEqual(next(iter(self.server.flows.values()))["status"], "PUBLISHED")

	def test_a_published_form_is_immutable_and_a_new_version_replaces_it(self):
		self.assertTrue(self._apply(_manifest(self.gw, publish=True))["applied"])
		changed = copy.deepcopy(DEFINITION)
		changed["screens"][0]["title"] = "Changed after publish"
		plan = self._plan(_manifest(self.gw, definition=changed, publish=True))
		item = plan["items"][0]
		self.assertEqual((item["action"], item["issues"][0]["code"]), ("error", "form.published_immutable"))
		v2 = _manifest(self.gw, definition=changed, publish=True, version=2)
		item = self._plan(v2)["items"][0]
		self.assertEqual((item["action"], item["changes"][0]["replace"], item["changes"][0]["to"]), ("update", True, f"{NAME}_v2"))
		self.assertTrue(self._apply(v2)["applied"])
		self.assertEqual(sorted(f["name"] for f in self.server.flows.values()), [NAME, f"{NAME}_v2"])
		self.assertEqual(self._plan(v2)["summary"]["noop"], 1)

	def test_prune_unlinks_and_prune_external_deprecates(self):
		opts = {"bundle": "cfgform/b", "prune": True}
		self.assertTrue(self._apply(_manifest(self.gw, publish=True), **opts)["applied"])
		flow = next(iter(self.server.flows.values()))
		gone = engine.apply([], opts=PlanOptions(**opts))
		self.assertEqual(gone["items"][0]["action"], "unlink")
		self.assertEqual(flow["status"], "PUBLISHED")
		again = self._apply(_manifest(self.gw, publish=True), **opts)  # Huf does not re-adopt a published flow it cannot read back
		self.assertEqual(again["items"][0]["error"]["code"], "form_name_taken")
		self.assertTrue(self._apply(_manifest(self.gw, publish=True, version=2), **opts)["applied"])
		hard = engine.apply([], opts=PlanOptions(**opts, prune_external=True))
		self.assertTrue(hard["applied"], hard)
		self.assertEqual(sorted(f["status"] for f in self.server.flows.values()), ["DEPRECATED", "PUBLISHED"])

	def test_a_service_user_can_apply_a_form_and_a_bare_user_cannot(self):
		from huf.ai.permissions_api import create_service_user

		service_users.ensure_service_role()
		out = create_service_user(f"cfgform-svc-{frappe.generate_hash(length=5)}", service_users.SERVICE_ROLE)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.db.delete("Huf API Key", {"owner": out["user"]}),
			frappe.db.delete("Huf User Role", {"user": out["user"]}), frappe.delete_doc("User", out["user"], force=True, ignore_permissions=True)))
		frappe.set_user(out["user"])
		res = self._apply(_manifest(self.gw))
		self.assertTrue(res["applied"], res)
		frappe.set_user("Administrator")
		email = "cfgform-nobody@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Nobody", "send_welcome_email": 0}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		frappe.set_user(email)
		item = self._plan(_manifest(self.gw))["items"][0]
		self.assertEqual((item["action"], item["error"]["code"]), ("error", "authorization_failed"))
