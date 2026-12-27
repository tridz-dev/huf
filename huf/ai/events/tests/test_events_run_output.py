"""``flow_run.completed`` carries the End step's value, only for the keys a site allows."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.events import producers, run_output
from huf.ai.events.tests.test_events_outbox import _ctx
from huf.api.v1.events import handlers as endpoint
from huf.ai.graph.executor import GraphContext

OUTPUT = {"ok": True, "wf_effects": [{"kind": "note"}], "customer_phone": "+971500000000"}


class TestRunOutput(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Huf Event")
		frappe.local.form_dict = frappe._dict()
		self.addCleanup(frappe.db.rollback)
		ctx = GraphContext()
		ctx.node_outputs["end"] = OUTPUT
		graph = SimpleNamespace(graph={"nodes": [{"id": "end", "type": "output"}, {"id": "mid", "type": "transform"}]})
		for patcher in (patch("huf.ai.flow.engine._context_of", return_value=ctx), patch("huf.ai.flow.engine._pinned_version", return_value=graph)):
			patcher.start()
			self.addCleanup(patcher.stop)
		self.run_doc = frappe._dict(name="FR-OUT", flow_id="f1", status="Success", trigger_payload=None, gateway_event=None)

	def _completed(self, node_id="end", keys=None):
		with patch.dict(frappe.conf, {run_output.CONF_KEY: keys or []}):
			producers.on_flow_event(self.run_doc, "flow_completed", {"node_id": node_id})
		frappe.local.form_dict = frappe._dict(types="flow_run.completed")
		return endpoint.handle_list_events(_ctx())["items"][-1]["data"]

	def test_nothing_is_added_unless_the_site_allows_keys(self):
		self.assertNotIn("output", self._completed())

	def test_only_the_allowed_top_level_keys_are_included(self):
		self.assertEqual(self._completed(keys=["ok", "wf_effects"])["output"], {"ok": True, "wf_effects": [{"kind": "note"}]})

	def test_a_comma_string_works_and_a_non_output_step_adds_nothing(self):
		with patch.dict(frappe.conf, {run_output.CONF_KEY: "ok, wf_effects"}):
			self.assertEqual(run_output.allowed_keys(), ["ok", "wf_effects"])
		self.assertNotIn("output", self._completed(node_id="mid", keys=["ok"]))
		self.assertIsNone(run_output.of_run(self.run_doc, None))
