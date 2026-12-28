# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A bundle that holds a published Flow and the template its ``send.message`` step sends applies on the first try.

External kinds (``WhatsAppTemplate``) are written after local ones (``Flow``), so the Flow's publish check used to look the
template up before the same apply had submitted it and refuse with ``TEMPLATE_MISSING``. The check now counts a template
the apply declares (same name, gateway and language, planned without an error).
"""

from __future__ import annotations

import frappe

from huf.ai.flow.runs import preflight
from huf.ai.whatsapp.tests.test_config_whatsapp_template import _manifest as _template
from huf.ai.whatsapp.tests.test_whatsapp_fake_graph import FakeGraphCase
from huf.api.v1.config import engine, schemas
from huf.api.v1.config.options import PlanOptions
from huf.api.v1.config.schemas import Manifest
from huf.huf.doctype.flow_definition.test_flow_definition import _valid_definition

TEMPLATE = "cfgtpl_order_receipt"
FLOW = "cfgtpl-order-flow"
BUNDLE = "cfgtpl/order"


def _flow(gateway, template=TEMPLATE, language="en"):
	send = {
		"gateway": gateway, "recipient": {"$from": "input.phone"}, "category": "service", "template": template,
		"language": language, "parameters": [{"$from": "input.name"}, {"$from": "input.when"}],
	}
	graph = _valid_definition(FLOW)
	graph["nodes"][0]["next"] = "send"
	graph["nodes"].insert(1, {"id": "send", "type": "send.message", "config": send, "next": "finish"})
	return {"apiVersion": "huf.dev/v1", "kind": "Flow", "metadata": {"name": FLOW}, "spec": {"definition": graph, "publish": True}}


class TestDeclaredTemplateLookup(FakeGraphCase):
	"""``template_exists`` counts a template only while an apply that declares it is writing."""

	MODE = "bridge"

	def test_only_a_matching_declared_template_counts(self):
		gw = self.bridge_gateway.name
		declared = Manifest("WhatsAppTemplate", TEMPLATE, {"gateway": gw, "language": "en"})
		self.assertFalse(preflight.template_exists(TEMPLATE, gw, "en"))
		token = engine._DECLARED.set((declared,))
		try:
			self.assertTrue(preflight.template_exists(TEMPLATE, gw, "en"))
			self.assertTrue(preflight.template_exists(TEMPLATE, None, None))
			self.assertFalse(preflight.template_exists(TEMPLATE, gw, "ar"))
			self.assertFalse(preflight.template_exists(TEMPLATE, "some-other-gateway", "en"))
			self.assertFalse(preflight.template_exists(TEMPLATE + "_x", gw, "en"))
		finally:
			engine._DECLARED.reset(token)
		self.assertFalse(preflight.template_exists(TEMPLATE, gw, "en"))
		self.assertEqual(engine.declared("WhatsAppTemplate"), [])


class TestBundleTemplateOrder(FakeGraphCase):
	MODE = "bridge"

	def setUp(self):
		super().setUp()
		self._need_bridge()
		self.gw = self.bridge_gateway.name
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		if frappe.db.exists("Flow Definition", FLOW):
			frappe.delete_doc("Flow Definition", FLOW, force=True, ignore_permissions=True)
		for dt, filt in (("Huf Config Resource", {"resource_name": ["like", "cfgtpl%"]}), ("Huf Config Revision", {"bundle": ["like", "cfgtpl/%"]})):
			for name in frappe.get_all(dt, filters=filt, pluck="name"):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)

	def _apply(self, *manifests, atomic=True):
		return engine.apply(schemas.parse_request({"manifests": list(manifests)})[0], atomic=atomic, opts=PlanOptions(bundle=BUNDLE))

	def _status(self, res):
		return {(i["kind"], i["name"]): i.get("status") for i in res["items"]}

	def test_flow_and_its_template_apply_together_on_the_first_try(self):
		res = self._apply(_flow(self.gw), _template(self.gw, name=TEMPLATE))
		self.assertTrue(res["applied"], res)
		self.assertEqual(self._status(res), {("Flow", FLOW): "applied", ("WhatsAppTemplate", TEMPLATE): "submitted"})
		self.assertEqual(frappe.db.get_value("Flow Definition", FLOW, "status"), "Active")
		self.assertIn((TEMPLATE, "en"), self.server.templates)
		self.assertEqual(engine.declared("WhatsAppTemplate"), [])  # the scope ends with the apply
		again = self._apply(_flow(self.gw), _template(self.gw, name=TEMPLATE))
		self.assertTrue(again["applied"], again)
		self.assertEqual(again["summary"]["noop"], 2, again)

	def test_a_template_not_in_the_request_is_still_missing(self):
		res = self._apply(_flow(self.gw))
		self.assertFalse(res["applied"])
		self.assertIn("TEMPLATE_MISSING", res["items"][0]["error"]["message"])
		self.assertFalse(frappe.db.exists("Flow Definition", FLOW))

	def test_a_declared_template_in_another_language_does_not_count(self):
		res = self._apply(_flow(self.gw, language="ar"), _template(self.gw, name=TEMPLATE))
		self.assertFalse(res["applied"])
		self.assertIn("TEMPLATE_MISSING", res["items"][0]["error"]["message"])
		self.assertEqual(self.server.templates, {})  # atomic: the external item never ran

	def test_a_template_that_fails_its_plan_does_not_count(self):
		bad = _template(self.gw, name=TEMPLATE, body="{{1}} your order is ready for pickup today", sample_values="Ann")
		res = self._apply(_flow(self.gw), bad, atomic=False)
		self.assertFalse(res["applied"])
		status = self._status(res)
		self.assertEqual(status[("WhatsAppTemplate", TEMPLATE)], "failed")
		self.assertEqual(status[("Flow", FLOW)], "failed")
		self.assertIn("TEMPLATE_MISSING", res["items"][0]["error"]["message"])
