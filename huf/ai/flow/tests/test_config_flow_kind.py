# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``Flow`` config kind: canonical no-op, node-level diff, publish dedupe, plan issues, capability gate, prune."""

from __future__ import annotations

import copy
import json
import unittest

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.service_access import service_users
from huf.api.v1.config import engine, kind_schemas, schemas
from huf.api.v1.config.options import PlanOptions
from huf.huf.doctype.flow_definition.test_flow_definition import _valid_definition

NAME = "cfgflow-pickup"


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


def _manifest(name=NAME, definition=None, **spec):
	body = {"definition": definition or _valid_definition(name), **spec}
	return {"apiVersion": "huf.dev/v1", "kind": "Flow", "metadata": {"name": name}, "spec": body}


class TestKindShape(unittest.TestCase):
	def test_schema_lists_the_flow_keys(self):
		props = kind_schemas.kind_schema("Flow")["properties"]["spec"]["properties"]
		for key in ("definition", "publish", "note", "live_send", "flow_name", "description", "category"):
			self.assertIn(key, props)

	def test_definition_is_required_and_unknown_keys_refused(self):
		with self.assertRaises(Exception):
			engine.validate_manifests(_parse(_manifest(definition=None) | {"spec": {}}))
		with self.assertRaises(Exception):
			engine.validate_manifests(_parse(_manifest(bogus=1)))
		with self.assertRaises(Exception):
			engine.validate_manifests(_parse(_manifest(publish=False, live_send=True)))
		engine.validate_manifests(_parse(_manifest(publish=True)))


class TestFlowKind(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		for name in frappe.get_all("Flow Definition", filters={"flow_id": ["like", "cfgflow-%"]}, pluck="name"):
			frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Resource", filters={"resource_name": ["like", "cfgflow-%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Revision", filters={"bundle": ["like", "cfgflow/%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Revision", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _plan(self, *manifests, **opts):
		return engine.plan(_parse(*manifests), PlanOptions(**opts), save=False)

	def _apply(self, *manifests, **opts):
		return engine.apply(_parse(*manifests), opts=PlanOptions(**opts))

	def test_create_then_reapply_is_a_noop_and_one_node_is_one_update(self):
		res = self._apply(_manifest())
		self.assertTrue(res["applied"], res)
		self.assertEqual(res["items"][0]["action"], "create")
		doc = frappe.get_doc("Flow Definition", NAME)
		self.assertEqual((doc.status, doc.flow_name), ("Draft", NAME))
		again = self._plan(_manifest())
		self.assertEqual(again["summary"]["noop"], 1, again)
		# key order and whitespace in the manifest do not matter
		reordered = copy.deepcopy(_valid_definition(NAME))
		reordered["nodes"] = [dict(reversed(list(n.items()))) for n in reordered["nodes"]]
		self.assertEqual(self._plan(_manifest(definition=reordered))["summary"]["noop"], 1)
		changed = _valid_definition(NAME)
		changed["nodes"][1]["config"]["value"] = "changed"
		item = self._plan(_manifest(definition=changed))["items"][0]
		self.assertEqual(item["action"], "update")
		entry = next(c for c in item["changes"] if c["field"] == "definition")
		self.assertEqual([c["id"] for c in entry["steps"]["changed"]], ["finish"])
		self.assertEqual((entry["steps"]["added"], entry["steps"]["removed"]), ([], []))

	def test_publish_records_one_version_and_republishing_the_same_graph_adds_none(self):
		res = self._apply(_manifest(publish=True, note="first"))
		self.assertTrue(res["applied"], res)
		self.assertEqual(frappe.db.get_value("Flow Definition", NAME, "status"), "Active")
		self.assertEqual(frappe.db.count("Flow Version", {"flow": NAME}), 1)
		self.assertEqual(self._plan(_manifest(publish=True, note="first"))["summary"]["noop"], 1)
		# unpublish and publish again: the status flips, the graph is the same, so no second version
		self.assertTrue(self._apply(_manifest(publish=False))["applied"])
		self.assertEqual(frappe.db.get_value("Flow Definition", NAME, "status"), "Draft")
		self.assertTrue(self._apply(_manifest(publish=True))["applied"])
		self.assertEqual(frappe.db.count("Flow Version", {"flow": NAME}), 1)
		changed = _valid_definition(NAME)
		changed["nodes"][1]["config"]["value"] = "v2"
		self.assertTrue(self._apply(_manifest(definition=changed, publish=True))["applied"])
		self.assertEqual(frappe.db.count("Flow Version", {"flow": NAME}), 2)

	def test_webhook_secret_is_kept_on_update_and_never_diffed(self):
		self._apply(_manifest())
		before = json.loads(frappe.db.get_value("Flow Definition", NAME, "definition_json"))["nodes"][0]["config"]["secret"]
		manifest_graph = _valid_definition(NAME)
		manifest_graph["nodes"][0]["config"].pop("secret")
		self.assertEqual(self._plan(_manifest(definition=manifest_graph))["summary"]["noop"], 1)
		manifest_graph["nodes"][1]["config"]["value"] = "x"
		self.assertTrue(self._apply(_manifest(definition=manifest_graph))["applied"])
		after = json.loads(frappe.db.get_value("Flow Definition", NAME, "definition_json"))["nodes"][0]["config"]["secret"]
		self.assertEqual(before, after)

	def test_plan_is_the_validator_with_pointers(self):
		broken = _valid_definition(NAME)
		broken["nodes"][0]["next"] = "nowhere"
		item = self._plan(_manifest(definition=broken))["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertTrue(item["issues"][0]["path"].startswith("/definition"))
		self.assertEqual(item["issues"][0]["severity"], "error")
		self.assertFalse(frappe.db.exists("Flow Definition", NAME))
		unfinished = _valid_definition(NAME)
		unfinished["nodes"][0] = {"id": "start", "type": "trigger.unset", "config": {}, "next": "finish"}
		draft = self._plan(_manifest(definition=unfinished))["items"][0]
		self.assertEqual(draft["action"], "create")  # a draft may be unfinished
		live = self._plan(_manifest(definition=unfinished, publish=True))["items"][0]
		self.assertEqual(live["action"], "error")
		self.assertTrue(any(i["code"].startswith("flow.") for i in live["issues"]))

	def test_live_send_is_switched_on_after_each_publish(self):
		self.assertTrue(self._apply(_manifest(publish=True, live_send=True))["applied"])
		self.assertEqual(frappe.db.get_value("Flow Definition", NAME, "live_send"), 1)
		changed = _valid_definition(NAME)
		changed["nodes"][1]["config"]["value"] = "v2"
		plan = self._plan(_manifest(definition=changed, publish=True, live_send=True))
		self.assertIn("live_send", [c["field"] for c in plan["items"][0]["changes"]])
		self.assertTrue(self._apply(_manifest(definition=changed, publish=True, live_send=True))["applied"])
		self.assertEqual(frappe.db.get_value("Flow Definition", NAME, "live_send"), 1)
		self.assertEqual(self._plan(_manifest(definition=changed, publish=True, live_send=True))["summary"]["noop"], 1)

	def test_prune_removes_a_dropped_flow(self):
		opts = {"bundle": "cfgflow/prune", "prune": True}
		self.assertTrue(self._apply(_manifest(), _manifest("cfgflow-second"), **opts)["applied"])
		res = self._apply(_manifest(), **opts)
		self.assertTrue(res["applied"], res)
		self.assertFalse(frappe.db.exists("Flow Definition", "cfgflow-second"))
		self.assertTrue(frappe.db.exists("Flow Definition", NAME))

	def test_a_channel_builder_service_user_can_apply_flows_without_doc_permissions(self):
		service_users.ensure_service_role()
		from huf.ai.permissions_api import create_service_user

		out = create_service_user(f"cfgflow-svc-{frappe.generate_hash(length=5)}", service_users.SERVICE_ROLE)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.db.delete("Huf API Key", {"owner": out["user"]}),
			frappe.db.delete("Huf User Role", {"user": out["user"]}), frappe.delete_doc("User", out["user"], force=True, ignore_permissions=True)))
		frappe.db.commit()
		frappe.set_user(out["user"])
		self.assertNotIn("System Manager", frappe.get_roles())
		res = self._apply(_manifest(publish=True))
		self.assertTrue(res["applied"], res)
		self.assertEqual(self._plan(_manifest(publish=True))["summary"]["noop"], 1)  # the same user reads it back: plan is a no-op
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Flow Definition", NAME, "status"), "Active")

	def test_a_service_user_may_publish_a_flow_started_by_a_chat_message(self):
		"""A chat trigger needs write authority on its gateway and flows.publish_sensitive; the preset holds both as capabilities."""
		from huf.ai.permissions_api import create_service_user

		for old in frappe.get_all("Gateway", filters={"gateway_name": "cfgflow-chat-gw"}, fields=["name", "integration_settings"]):  # a run that was cut short
			frappe.delete_doc("Gateway", old.name, force=True, ignore_permissions=True)
			frappe.delete_doc("Integration Settings", old.integration_settings, force=True, ignore_permissions=True)
		settings = frappe.get_doc({"doctype": "Integration Settings", "service": "whatsapp", "credentials": [
			{"key": "phone_number_id", "value": "555" + str(int(frappe.generate_hash(length=7), 16) % 10**8).zfill(8)},
			{"key": "access_token", "value": "tok"}, {"key": "webhook_verify_token", "value": "verify"}, {"key": "app_secret", "value": "sec"}]}).insert(ignore_permissions=True)
		gateway = frappe.get_doc({"doctype": "Gateway", "gateway_name": "cfgflow-chat-gw", "provider": "WhatsApp", "is_enabled": 1,
			"integration_settings": settings.name, "execution_user": "Administrator", "direct_policy": "Allow list"}).insert(ignore_permissions=True)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("Gateway", gateway.name, force=True, ignore_permissions=True),
			frappe.delete_doc("Integration Settings", settings.name, force=True, ignore_permissions=True), frappe.db.commit()))
		definition = _valid_definition(NAME)
		definition["nodes"][0] = {"id": "start", "type": "trigger.whatsapp", "config": {"gateway": gateway.name}, "next": "finish"}
		service_users.ensure_service_role()
		out = create_service_user(f"cfgflow-chat-{frappe.generate_hash(length=5)}", service_users.SERVICE_ROLE)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.db.delete("Huf API Key", {"owner": out["user"]}),
			frappe.db.delete("Huf User Role", {"user": out["user"]}), frappe.delete_doc("User", out["user"], force=True, ignore_permissions=True)))
		frappe.db.commit()
		frappe.set_user(out["user"])
		res = self._apply(_manifest(definition=definition, publish=True))
		self.assertTrue(res["applied"], res)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Flow Definition", NAME, "status"), "Active")
		from huf.ai.flow.gateways import dispatch

		self.assertIsNone(dispatch.owner_problem(out["user"], gateway.name))  # and a customer's message may still start it as that owner
		# the preset holds the narrow chat capability only: a document trigger or a web request is still refused
		frappe.set_user(out["user"])
		doc_event = _valid_definition("cfgflow-doc-event")
		doc_event["nodes"][0] = {"id": "start", "type": "trigger.doc-event", "config": {"doctype": "ToDo", "event": "after_insert"}, "next": "finish"}
		refused = self._apply(_manifest(name="cfgflow-doc-event", definition=doc_event, publish=True))
		self.assertFalse(refused["applied"], refused)

	def test_a_user_without_the_capability_is_refused(self):
		email = "cfgflow-nobody@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Nobody", "send_welcome_email": 0}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		frappe.db.commit()
		frappe.set_user(email)
		item = self._plan(_manifest())["items"][0]
		self.assertEqual((item["action"], item["error"]["code"]), ("error", "authorization_failed"))
