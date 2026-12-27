"""``save_flow_definition`` of the graph that is already stored writes nothing and keeps the version."""

from __future__ import annotations

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow import api as flow_api
from huf.ai.flow.catalog.definition_same import same_definition
from huf.ai.flow.tests.test_flow_wp11_security import _graph, _out

WEBHOOK = {"type": "trigger.webhook", "config": {"method": "POST", "secret": "x" * 36}}


class TestSaveIsANoopWhenUnchanged(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.flow_id = f"_test-save-{frappe.generate_hash(length=8)}"
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		frappe.db.rollback()
		if frappe.db.exists("Flow Definition", self.flow_id):
			frappe.delete_doc("Flow Definition", self.flow_id, force=True, ignore_permissions=True)
		frappe.db.commit()

	def test_same_definition_ignores_spacing_and_key_order(self):
		a = {"x": 1, "y": [1, 2]}
		self.assertTrue(same_definition(json.dumps(a), json.dumps({"y": [1, 2], "x": 1}, indent=2)))
		self.assertTrue(same_definition(a, json.dumps(a)))
		self.assertFalse(same_definition(json.dumps(a), json.dumps({"x": 2, "y": [1, 2]})))
		self.assertFalse(same_definition("not json", "not json"))
		self.assertFalse(same_definition(None, None))

	def test_repeated_identical_saves_keep_the_version(self):
		graph = _graph([_out("d", "ok")], WEBHOOK)
		first = flow_api.save_flow_definition(self.flow_id, graph)
		versions = [flow_api.save_flow_definition(self.flow_id, json.dumps(graph, indent=1))["version"] for _ in range(3)]
		self.assertEqual(set(versions), {first["version"]})
		changed = json.loads(json.dumps(graph))
		changed["nodes"][1]["config"]["value"] = "other"
		self.assertEqual(flow_api.save_flow_definition(self.flow_id, changed)["version"], first["version"] + 1)
		self.assertEqual(flow_api.save_flow_definition(self.flow_id, changed)["version"], first["version"] + 1)
