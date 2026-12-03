"""DB-free regression tests: flow-tool recursion guard, extract $ref."""

import unittest
from types import SimpleNamespace
from unittest import mock

import frappe

from huf.ai.flow.tool_exposure import flow_binding
from huf.ai.flow.tool_exposure.flow_binding import MAX_FLOW_TOOL_DEPTH, BoundFlow, invoke_bound_flow


def setUpModule():
	if not getattr(frappe.local, "site", None):
		import os
		import tempfile

		sites = tempfile.mkdtemp()
		os.makedirs(os.path.join(sites, "unit-test.localhost"))
		with open(os.path.join(sites, "unit-test.localhost", "site_config.json"), "w") as fh:
			fh.write("{}")
		with open(os.path.join(sites, "apps.txt"), "w") as fh:
			fh.write("frappe\n")
		frappe.init(site="unit-test.localhost", sites_path=sites)
		frappe.local.flags = frappe._dict()
		frappe.local.db = mock.MagicMock()
		frappe.logger = lambda *a, **k: mock.MagicMock(warning=lambda m: print("LOG", m))
		frappe.local.session = frappe._dict(user="Administrator")


def _bound(**kw):
	base = dict(binding_name="b", agent="a", flow="f1", flow_version=1, tool_name="flow__f1", description="d", input_schema={"type": "object"})
	return BoundFlow(**{**base, **kw})


class _Row(dict):
	def __getattr__(self, k):
		return self.get(k)


def _patched(row, contract_run_status="Success"):
	run = SimpleNamespace(name="RUN-1", status=contract_run_status, last_error=None, context_json="{}", reload=lambda: None)
	engine = mock.Mock()
	engine.create_flow_run.return_value = run
	state = {"row": _Row(row), "graph": {}}
	return engine, state


class TestInvokeGuards(unittest.TestCase):
	def tearDown(self):
		frappe.flags.huf_flow_tool_depth = 0
		frappe.flags.huf_flow_tool_ancestry = []

	def test_depth_limit(self):
		frappe.flags.huf_flow_tool_depth = MAX_FLOW_TOOL_DEPTH
		self.assertEqual(invoke_bound_flow(_bound(), {})["status"], "recursion_limit")

	def test_ancestry_cycle(self):
		frappe.flags.huf_flow_tool_ancestry = ["f1"]
		self.assertEqual(invoke_bound_flow(_bound(), {})["status"], "recursion_limit")

	def _run(self, row, **bound_kw):
		engine, state = _patched(row)
		info = {"eligible": True, "reasons": [], "state": state}
		with mock.patch.object(flow_binding, "_check_caller", return_value=None), mock.patch(
			"huf.ai.flow.tool_exposure.binding_validation.eligibility", return_value=info
		), mock.patch("huf.ai.flow.versions.service.graph_fingerprint", return_value="fp"), mock.patch.object(
			frappe.db, "get_value", return_value="fp"
		), mock.patch.object(frappe.db, "commit"), mock.patch.object(frappe, "enqueue") as enq, mock.patch(
			"huf.ai.flow.engine.create_flow_run", engine.create_flow_run
		), mock.patch("huf.ai.flow.engine.run_flow", engine.run_flow):
			res = invoke_bound_flow(_bound(**bound_kw), {})
		return res, engine, enq

	def test_sync_runs_inline(self):
		res, engine, enq = self._run({"expose_as_tool": 1, "status": "Active"})
		self.assertEqual(engine.create_flow_run.call_args.kwargs["mode"], "real")
		engine.run_flow.assert_called_once_with("RUN-1")
		enq.assert_not_called()
		self.assertTrue(res["ok"])
		self.assertEqual(frappe.flags.huf_flow_tool_depth, 0)
		self.assertEqual(frappe.flags.huf_flow_tool_ancestry, [])


class TestExtractRefError(unittest.TestCase):
	def test_unresolvable_ref_is_typed_failure(self):
		import jsonschema

		from huf.ai.flow.extract import node

		with self.assertRaises(Exception) as cm:
			jsonschema.validate({"a": 1}, {"$ref": "#/definitions/missing"})
		self.assertNotIsInstance(cm.exception, jsonschema.ValidationError)
		self.assertEqual(node._salvage_partial({"a": 1}, {"properties": {"a": {"$ref": "#/definitions/missing"}}}), {})
