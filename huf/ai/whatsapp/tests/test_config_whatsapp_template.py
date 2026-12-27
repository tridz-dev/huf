# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``WhatsAppTemplate`` config kind against the fake Graph API: plan is the validator (no Graph call), apply submits last."""

from __future__ import annotations

import json
import unittest

import frappe

from huf.ai.events import producers
from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.service_access import service_users
from huf.ai.whatsapp.tests.test_whatsapp_fake_graph import FakeGraphCase
from huf.api.v1.config import engine, kind_schemas, schemas
from huf.api.v1.config.options import PlanOptions

NAME = "cfgtpl_pickup"
BODY_EN = "Hi {{1}}, your laundry pickup is booked for {{2}} at our door."
BODY_AR = "مرحبا {{1}} تم حجز موعد استلام الغسيل الخاص بك يوم {{2}} بنجاح"


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


def _manifest(gateway, name=NAME, **spec):
	body = {"gateway": gateway, "category": "UTILITY", "language": "en", "body": BODY_EN, "sample_values": "Ann,Friday 10 AM", "footer": "Thanks for choosing us", **spec}
	return {"apiVersion": "huf.dev/v1", "kind": "WhatsAppTemplate", "metadata": {"name": name}, "spec": body}


class TestKindShape(unittest.TestCase):
	def test_registered_external_and_schema(self):
		from huf.api.v1.config.appliers import get_applier

		self.assertTrue(get_applier("WhatsAppTemplate").external)
		props = kind_schemas.kind_schema("WhatsAppTemplate")["properties"]["spec"]["properties"]
		for key in ("gateway", "category", "language", "solutions", "body", "buttons"):
			self.assertIn(key, props)
		for bad in ({"language": ""}, {"category": "NOPE"}, {"bogus": 1}, {"gateway": ""}, {"solutions": "x"}):
			with self.assertRaises(Exception, msg=str(bad)):
				engine.validate_manifests(_parse(_manifest("g", **bad)))


class TestWhatsAppTemplateKind(FakeGraphCase):
	MODE = "bridge"

	def setUp(self):
		super().setUp()
		self._need_bridge()
		frappe.db.delete("Huf Event")
		self.gw = self.bridge_gateway.name
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		for dt, filt in (("Huf Config Resource", {"resource_name": ["like", "cfgtpl%"]}), ("Huf Config Revision", {"bundle": ["like", "cfgtpl/%"]})):
			for name in frappe.get_all(dt, filters=filt, pluck="name"):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)

	def _plan(self, *manifests, **opts):
		return engine.plan(_parse(*manifests), PlanOptions(**opts), save=False)

	def _apply(self, *manifests, **opts):
		return engine.apply(_parse(*manifests), opts=PlanOptions(**opts))

	def _posts(self):
		return len(self.server.requests_to("POST", "/message_templates"))

	def test_plan_is_the_validator_and_makes_no_graph_call(self):
		bad = _manifest(self.gw, body="{{1}} your order is ready for pickup today", sample_values="Ann")
		before = len(self.server.requests)
		item = self._plan(bad)["items"][0]
		self.assertEqual((item["action"], item["external"]), ("error", True))
		paths = {i["path"]: i["code"] for i in item["issues"]}
		self.assertEqual(paths["/spec/body"], "template.body_starts_with_variable")
		self.assertEqual(len(self.server.requests), before)  # dry-run: zero Graph calls
		self.assertEqual(self._posts(), 0)
		clean = self._plan(_manifest(self.gw))["items"][0]
		self.assertEqual((clean["action"], clean.get("issues")), ("create", None))
		self.assertEqual(len(self.server.requests), before)
		bad_name = self._plan(_manifest(self.gw, name="Bad-Name"))["items"][0]
		self.assertEqual(bad_name["action"], "error")

	def test_apply_submits_one_post_last_and_reapply_is_a_noop(self):
		res = self._apply(_manifest(self.gw), _manifest(self.gw, name=NAME + "_ar", language="ar", body=BODY_AR, sample_values="Ann,Friday"), bundle="cfgtpl/ev")
		self.assertTrue(res["applied"], res)
		first, second = res["items"]
		self.assertEqual((first["status"], first["external"]), ("submitted", True))
		self.assertTrue(first["operation_id"].startswith("op_") and first["operation_id"] != second["operation_id"])
		self.assertEqual(self._posts(), 2)
		self.assertEqual({k for k in self.server.templates}, {(NAME, "en"), (NAME + "_ar", "ar")})
		self.assertEqual(frappe.db.get_value("WhatsApp Templates", f"{NAME}-en", "status"), "PENDING")
		events = frappe.get_all("Huf Event", filters={"event_type": "operation.submitted"}, fields=["subject_name", "operation_id", "bundle"], order_by="name asc")
		self.assertEqual([(e.subject_name, e.operation_id, e.bundle) for e in events],
			[(f"{NAME}-en", first["operation_id"], "cfgtpl/ev"), (f"{NAME}_ar-ar", second["operation_id"], "cfgtpl/ev")])  # one event each, with the bundle
		again = self._plan(_manifest(self.gw))
		self.assertEqual(again["summary"]["noop"], 1, again)
		self.assertTrue(self._apply(_manifest(self.gw))["applied"])
		self.assertEqual(self._posts(), 2)

	def test_review_result_completes_or_fails_the_operation(self):
		ar = _manifest(self.gw, name=NAME + "_ar", language="ar", body=BODY_AR, sample_values="Ann,Friday")
		res = self._apply(_manifest(self.gw), ar)
		ops = [i["operation_id"] for i in res["items"]]
		bridge.record_template_webhook({"kind": "status", "event": "APPROVED", "status": "APPROVED", "message_template_id": frappe.db.get_value("WhatsApp Templates", f"{NAME}-en", "id"),
			"message_template_name": NAME, "message_template_language": "en"}, self.account.name)
		bridge.record_template_webhook({"kind": "status", "event": "REJECTED", "status": "REJECTED", "reason": "INCORRECT_CATEGORY",
			"message_template_id": frappe.db.get_value("WhatsApp Templates", f"{NAME}_ar-ar", "id"), "message_template_name": NAME + "_ar", "message_template_language": "ar"}, self.account.name)
		done = frappe.get_all("Huf Event", filters={"event_type": ["in", ["operation.completed", "operation.failed"]]},
			fields=["event_type", "subject_name", "operation_id"], order_by="name asc")
		self.assertEqual([(d.event_type, d.subject_name, d.operation_id) for d in done],
			[("operation.completed", f"{NAME}-en", ops[0]), ("operation.failed", f"{NAME}_ar-ar", ops[1])])

	def test_a_one_field_change_is_one_edit_after_approval(self):
		self._apply(_manifest(self.gw))
		self.server.approve(NAME)
		self.assertTrue(mgmt_sync(self.account.name)["success"])
		changed = _manifest(self.gw, footer="See you soon")
		item = self._plan(changed)["items"][0]
		self.assertEqual(item["action"], "update")
		self.assertEqual([(c["field"], c["fields"]) for c in item["changes"]], [("template", ["footer"])])
		before = self._posts()
		res = self._apply(changed)
		self.assertTrue(res["applied"], res)
		self.assertEqual(res["items"][0]["status"], "submitted")
		self.assertEqual(frappe.db.get_value("WhatsApp Templates", f"{NAME}-en", "footer"), "See you soon")
		self.assertEqual(self._posts(), before)  # the edit is not a create
		self.assertEqual(self._plan(changed)["summary"]["noop"], 1)
		moved = self._plan(_manifest(self.gw, language="ar"))["items"][0]
		self.assertEqual(moved["action"], "error")  # the language of an existing template cannot change

	def test_a_meta_refusal_is_reported_and_nothing_is_recorded_as_applied(self):
		self._apply(_manifest(self.gw))
		changed = _manifest(self.gw, footer="Edited while pending")
		res = self._apply(changed)  # a PENDING template cannot be edited at Meta
		item = res["items"][0]
		self.assertFalse(res["applied"])
		self.assertEqual(item["status"], "failed")
		self.assertTrue(item["error"]["code"].startswith("template_"), item)

	def test_prune_unlinks_and_prune_external_deletes(self):
		opts = {"bundle": "cfgtpl/b", "prune": True}
		self.assertTrue(self._apply(_manifest(self.gw), **opts)["applied"])
		gone = engine.apply([], opts=PlanOptions(**opts))
		self.assertTrue(gone["applied"], gone)
		self.assertEqual(gone["items"][0]["action"], "unlink")
		self.assertTrue(frappe.db.exists("WhatsApp Templates", f"{NAME}-en"))  # still at Meta
		self.assertTrue(self._apply(_manifest(self.gw), **opts)["applied"])
		hard = engine.apply([], opts=PlanOptions(**opts, prune_external=True))
		self.assertTrue(hard["applied"], hard)
		self.assertFalse(frappe.db.exists("WhatsApp Templates", f"{NAME}-en"))

	def test_solutions_declare_template_usage(self):
		solution = {"apiVersion": "huf.dev/v1", "kind": "Solution", "metadata": {"name": "cfgtpl-sol"},
			"spec": {"gateway": self.gw, "purpose": "updates", "entry_points": [{"match_type": "Catch-all"}]}}
		self.addCleanup(self._drop_solution)
		res = self._apply(solution, _manifest(self.gw, solutions=["cfgtpl-sol"]))
		self.assertTrue(res["applied"], res)
		sol = frappe.db.get_value("Solution", {"title": "cfgtpl-sol"})
		self.assertEqual(frappe.db.count("Template Usage", {"template": NAME, "solution": sol}), 1)
		self.assertEqual(self._plan(solution, _manifest(self.gw, solutions=["cfgtpl-sol"]))["summary"]["noop"], 2)

	def _drop_solution(self):
		for sol in frappe.get_all("Solution", filters={"title": "cfgtpl-sol"}, pluck="name"):
			for dt in ("Template Usage", "Gateway Binding"):
				for row in frappe.get_all(dt, filters={"solution": sol}, pluck="name"):
					frappe.delete_doc(dt, row, force=True, ignore_permissions=True)
			frappe.delete_doc("Solution", sol, force=True, ignore_permissions=True)

	def test_a_service_user_with_the_template_capability_can_apply_and_a_bare_user_cannot(self):
		from huf.ai.permissions_api import create_service_user

		service_users.ensure_service_role()
		out = create_service_user(f"cfgtpl-svc-{frappe.generate_hash(length=5)}", service_users.SERVICE_ROLE)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.db.delete("Huf API Key", {"owner": out["user"]}),
			frappe.db.delete("Huf User Role", {"user": out["user"]}), frappe.delete_doc("User", out["user"], force=True, ignore_permissions=True)))
		frappe.set_user(out["user"])
		self.assertNotIn("System Manager", frappe.get_roles())
		res = self._apply(_manifest(self.gw))
		self.assertTrue(res["applied"], res)
		frappe.set_user("Administrator")
		email = "cfgtpl-nobody@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Nobody", "send_welcome_email": 0}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		frappe.set_user(email)
		item = self._plan(_manifest(self.gw, ))["items"][0]
		self.assertEqual((item["action"], item["error"]["code"]), ("error", "authorization_failed"))


def mgmt_sync(account):
	from huf.ai.whatsapp import management as mgmt

	return mgmt.sync_templates(account=account)
