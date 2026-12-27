# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``WhatsAppTemplate`` config kind for a gateway with no WhatsApp Account (Huf's own store), against the fake Graph API."""

from __future__ import annotations

import json

import frappe

from huf.ai.whatsapp.templates_direct import edits, ops, store
from huf.ai.whatsapp.tests.test_templates_direct import GW, _Base
from huf.api.v1.config import engine, schemas
from huf.api.v1.config.options import PlanOptions

NAME = "cfgdt_order"


def _m(name=NAME, **spec):
	body = {"gateway": GW, "category": "UTILITY", "language": "en_US", "body": "Hi {{1}}, order {{2}} shipped.",
		"sample_values": "Sam,A100", "footer": "Thanks", **spec}
	return {"apiVersion": "huf.dev/v1", "kind": "WhatsAppTemplate", "metadata": {"name": name}, "spec": body}


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


class TestDirectTemplateKind(_Base):
	def setUp(self):
		super().setUp()
		self.start = len(self.server.requests)  # the fake server is shared by the class
		self.addCleanup(self._drop_ledger)

	def _drop_ledger(self):
		for name in frappe.get_all("Huf Config Resource", filters={"resource_name": ["like", "cfgdt%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _plan(self, *m, **o):
		return engine.plan(_parse(*m), PlanOptions(**o), save=False)

	def _apply(self, *m, **o):
		return engine.apply(_parse(*m), opts=PlanOptions(**o))

	def _requests(self, method, suffix):
		return [r for r in self.server.requests[self.start:] if r["method"] == method and r["path"].endswith(suffix)]

	def test_plan_validates_with_no_graph_call(self):
		before = len(self.server.requests)
		item = self._plan(_m(body="{{1}} your order shipped", sample_values="Sam"))["items"][0]
		self.assertEqual(item["action"], "error")
		self.assertIn("/spec/body", {i["path"] for i in item["issues"]})
		self.assertEqual(self._plan(_m())["items"][0]["action"], "create")
		self.assertEqual(len(self.server.requests), before)

	def test_apply_creates_in_the_store_edits_after_approval_and_reapply_is_a_noop(self):
		res = self._apply(_m())
		self.assertTrue(res["applied"], res)
		item = res["items"][0]
		self.assertEqual((item["status"], item["doctype"]), ("submitted", store.DOCTYPE))
		self.assertEqual(item["docname"], store.find(GW, NAME, "en_US"))
		self.assertEqual(len(self._requests("POST", "/message_templates")), 1)
		self.assertEqual(self._plan(_m())["summary"]["noop"], 1)

		self.server.approve(NAME, "en_US")
		self.assertTrue(ops.sync(GW)["success"])  # the store now holds Meta's echo of the components
		self.assertEqual(self._plan(_m())["summary"]["noop"], 1)  # Meta's echo is not a change
		changed = _m(footer="See you soon")
		plan = self._plan(changed)["items"][0]
		self.assertEqual((plan["action"], plan["changes"][0]["fields"]), ("update", ["components"]))
		res = self._apply(changed)
		self.assertTrue(res["applied"], res)
		self.assertEqual(len(self._requests("POST", "/message_templates")), 1)  # an edit, not a create
		row = frappe.get_doc(store.DOCTYPE, store.find(GW, NAME, "en_US"))
		self.assertEqual(row.status, "PENDING")
		self.assertIn("See you soon", json.dumps(json.loads(row.components)))
		self.assertEqual(self._plan(changed)["summary"]["noop"], 1)

	def test_a_meta_refusal_of_an_edit_is_reported(self):
		self._apply(_m())  # PENDING: Meta does not allow an edit yet
		res = self._apply(_m(footer="Too soon"))
		self.assertFalse(res["applied"])
		self.assertEqual(res["items"][0]["error"]["code"], "template_not_editable")

	def test_prune_external_deletes_at_meta_and_in_the_store(self):
		opts = {"bundle": "cfgdt/b", "prune": True}
		self.assertTrue(self._apply(_m(), **opts)["applied"])
		gone = engine.apply([], opts=PlanOptions(**opts, prune_external=True))
		self.assertTrue(gone["applied"], gone)
		self.assertIsNone(store.find(GW, NAME, "en_US"))
		self.assertEqual(len(self._requests("DELETE", "/message_templates")), 1)
		self.assertNotIn((NAME, "en_US"), self.server.templates)

	def test_a_library_template_is_accepted_at_plan_time_and_created(self):
		lib = {"apiVersion": "huf.dev/v1", "kind": "WhatsAppTemplate", "metadata": {"name": "cfgdt_delivery"},
			"spec": {"gateway": GW, "category": "UTILITY", "language": "en_US", "library_template_name": "delivery_update_1",
				"library_template_button_inputs": [{"type": "URL", "url": {"base_url": "https://www.example.com/{{1}}",
					"url_suffix_example": "https://www.example.com/A100"}}]}}
		self.assertEqual(self._plan(lib)["items"][0]["action"], "create")
		bad = json.loads(json.dumps(lib))
		bad["spec"]["body"] = "not allowed"
		self.assertEqual(self._plan(bad)["items"][0]["action"], "error")
		res = self._apply(lib)
		self.assertTrue(res["applied"], res)
		post = json.loads(self._requests("POST", "/message_templates")[-1]["raw"])
		self.assertNotIn("components", post)
		self.assertEqual(self._plan(lib)["summary"]["noop"], 1)

	def test_whitelisted_edit_and_delete(self):
		from huf.ai.whatsapp.templates_direct import api

		ops.create(GW, self._payload())
		self.assertEqual(api.edit_gateway_template(GW, json.dumps(self._payload()))["error"], "not_editable")
		self.server.approve("td_order_update", "en_US")
		ops.sync(GW)
		self.assertTrue(api.edit_gateway_template(GW, self._payload(template="Hello {{1}}, order {{2}} is on its way."))["success"])
		self.assertEqual(edits.edit(GW, self._payload(template_name="td_missing"))["error"], "not_found")
		self.assertTrue(api.delete_gateway_template(GW, "td_order_update", "en_US")["success"])
		self.assertEqual(store.rows(GW), [])
