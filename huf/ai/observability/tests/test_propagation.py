"""T03-PR2: trace propagation helpers and the run writers that use them."""

import json
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.observability import context, propagation
from huf.ai.observability.ids import is_valid_span_id, is_valid_trace_id, new_span_id, new_trace_id


class TestChildIds(IntegrationTestCase):
	def test_root_when_no_parent(self):
		ids = propagation.child_ids()
		self.assertTrue(is_valid_trace_id(ids["trace_id"]) and is_valid_span_id(ids["span_id"]))
		self.assertIsNone(ids["parent_span_id"])

	def test_inherits_current_span(self):
		with context.start_span("flow") as parent:
			ids = propagation.child_ids()
		self.assertEqual(ids["trace_id"], parent.trace_id)
		self.assertEqual(ids["parent_span_id"], parent.span_id)
		self.assertNotEqual(ids["span_id"], parent.span_id)

	def test_current_span_wins_over_explicit_parent_row(self):
		with context.start_span("flow") as parent:
			ids = propagation.child_ids("Agent Run", "does-not-exist")
		self.assertEqual(ids["trace_id"], parent.trace_id)

	def test_unknown_parent_row_falls_back_to_root(self):
		ids = propagation.child_ids("Agent Run", "does-not-exist")
		self.assertIsNone(ids["parent_span_id"])
		self.assertEqual(propagation.child_ids("Not A Doctype", "x")["parent_span_id"], None)

	def test_disabled_returns_empty_and_adopt_is_noop(self):
		with mock.patch.object(context, "is_enabled", return_value=False):
			self.assertEqual(propagation.child_ids(), {})
			self.assertEqual(propagation.tool_call_fields(), {})
			with propagation.adopt_row("Agent Run", "x"):
				pass

	def test_context_restored_after_adopt(self):
		before = context.current()
		run = _flow_run()
		with propagation.adopt_row("Agent Tool Call", run.name):
			self.assertEqual(context.current().span_id, run.span_id)
		self.assertIs(context.current(), before)


class TestEnqueueCarrier(IntegrationTestCase):
	def test_no_span_is_plain_enqueue(self):
		with mock.patch("frappe.enqueue") as enq:
			propagation.enqueue("a.b.c", x=1)
		enq.assert_called_once_with("a.b.c", x=1)

	def test_carrier_is_ids_only(self):
		with context.start_span("x") as span, mock.patch("frappe.enqueue") as enq:
			propagation.enqueue("a.b.c", x=1)
		args, kwargs = enq.call_args
		self.assertEqual(args[0], "huf.ai.observability.propagation.run_traced")
		self.assertEqual(kwargs["_method"], "a.b.c")
		self.assertEqual(kwargs["x"], 1)
		self.assertEqual(set(kwargs["_trace"]), {"trace_id", "parent_span_id", "traceparent"})
		self.assertEqual(kwargs["_trace"]["trace_id"], span.trace_id)

	def test_run_traced_adopts_carrier(self):
		seen = {}

		def target(**kw):
			seen["ids"] = propagation.child_ids()
			seen["kw"] = kw

		with context.start_span("x") as span:
			carrier = context.to_carrier()
		propagation.run_traced(target, _trace=carrier, a=1)
		self.assertEqual(seen["ids"]["parent_span_id"], span.span_id)
		self.assertEqual(seen["kw"], {"a": 1})
		self.assertIsNone(context.current())

	def test_malformed_carrier_ignored(self):
		propagation.run_traced(lambda: None, _trace={"trace_id": "zz"})


def _flow_run():
	ids = {"trace_id": new_trace_id(), "span_id": new_span_id(), "parent_span_id": None}
	return frappe.get_doc({"doctype": "Agent Tool Call", "tool": "t", **ids}).insert(ignore_permissions=True)


class TestToolCallRows(IntegrationTestCase):
	def test_schema_has_new_fields(self):
		meta = frappe.get_meta("Agent Tool Call")
		for f in ("flow_run", "flow_node_id", "started_at", "ended_at", "duration_ms", "span_kind"):
			self.assertTrue(meta.has_field(f), f)
			self.assertTrue(frappe.db.has_column("Agent Tool Call", f), f)

	def test_tool_call_fields_and_finish(self):
		with context.start_span("agent") as parent:
			fields = propagation.tool_call_fields("mcp_call", flow_run=None)
		self.assertEqual(fields["parent_span_id"], parent.span_id)
		self.assertEqual(fields["span_kind"], "mcp_call")
		doc = frappe.get_doc({"doctype": "Agent Tool Call", "tool": "t", **fields}).insert(ignore_permissions=True)
		propagation.finish_tool_call(doc)
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertIsNotNone(doc.ended_at)
		self.assertGreaterEqual(doc.duration_ms, 0)

	def test_finish_without_start_is_noop(self):
		doc = frappe.get_doc({"doctype": "Agent Tool Call", "tool": "t"})
		propagation.finish_tool_call(doc)
		self.assertFalse(doc.get("ended_at"))

	def test_telemetry_writer_stamps_ids_and_flow_link(self):
		from huf.ai.tools.call_telemetry import finalize_tool_call_telemetry, start_tool_call_telemetry
		from huf.ai.tools.invocation import RunContext, ToolResult

		ctx = RunContext(extra={"flow_run": "FR-x", "flow_node_id": "n1"})
		with context.start_span("flow") as parent, mock.patch(
			"huf.ai.mcp_client.find_unique_mcp_server_for_tool", return_value=None
		):
			with mock.patch.object(frappe.model.document.Document, "insert", autospec=True) as ins:
				start_tool_call_telemetry("noop", {}, ctx)
		doc = ins.call_args[0][0]
		self.assertEqual(doc.trace_id, parent.trace_id)
		self.assertEqual(doc.parent_span_id, parent.span_id)
		self.assertEqual((doc.flow_run, doc.flow_node_id, doc.span_kind), ("FR-x", "n1", "tool_call"))
		self.assertIsNotNone(doc.started_at)
		del finalize_tool_call_telemetry, ToolResult


class TestChainEndToEnd(IntegrationTestCase):
	def setUp(self):
		# run creation commits inside the engine, so remove what these tests wrote (other suites count rows)
		self.addCleanup(self._purge, {n: frappe.db.count(n) for n in ("Agent Run", "Agent Flow Run")})

	@staticmethod
	def _purge(before):
		for dt in ("Agent Run", "Agent Flow Run"):
			extra = frappe.db.count(dt) - before[dt]
			if extra > 0:
				for name in frappe.get_all(dt, order_by="creation desc", limit=extra, pluck="name"):
					frappe.db.delete(dt, {"name": name})
		frappe.db.commit()

	def test_flow_to_subflow_to_agent_run_share_trace(self):
		from huf.ai.flow import engine

		flow_ids = _make_flows(self)
		parent = engine.create_flow_run(flow_ids["parent"], ignore_permissions=True)
		self.assertTrue(is_valid_trace_id(parent.trace_id))
		self.assertIsNone(parent.parent_span_id)

		# subflow child: created while the parent row is adopted (what exec_flow_call does)
		with propagation.adopt_row("Agent Flow Run", parent.name):
			child = engine.create_flow_run(flow_ids["child"], ignore_permissions=True)
		self.assertEqual(child.trace_id, parent.trace_id)
		self.assertEqual(child.parent_span_id, parent.span_id)
		self.assertNotEqual(child.span_id, parent.span_id)

		# agent run for a node of the child
		node = {"id": "n1", "config": {}}
		with propagation.adopt_row("Agent Flow Run", child.name):
			run = engine._create_flow_agent_run(child, node, "tool", prompt="p", agent_name=None)
		self.assertEqual(run.trace_id, parent.trace_id)
		self.assertEqual(run.parent_span_id, child.span_id)

		rows = frappe.get_all("Agent Flow Run", {"trace_id": parent.trace_id}, pluck="name")
		self.assertCountEqual(rows, [parent.name, child.name])

	def test_resume_reads_trace_from_row_not_payload(self):
		from huf.ai.flow import engine

		flow_ids = _make_flows(self)
		run = engine.create_flow_run(flow_ids["parent"], ignore_permissions=True)
		seen = {}

		def spy(*a, **k):
			seen["ids"] = propagation.child_ids()
			raise engine.FlowDefinitionGone("gone")  # stops run_flow before executing anything

		with mock.patch.object(engine, "_pinned_version", side_effect=spy), mock.patch.object(
			engine, "_fail_flow_run"
		):
			engine.run_flow(run.name)
		self.assertEqual(seen["ids"]["trace_id"], run.trace_id)
		self.assertEqual(seen["ids"]["parent_span_id"], run.span_id)
		self.assertIsNone(context.current())  # scope closed even when run_flow returned early

	def test_agent_run_inherits_from_parent_run_row(self):
		from huf.ai.agent.integration import _trace_ids_for_new_run

		parent = _flow_run_as_agent_run()
		ids = _trace_ids_for_new_run(parent.name)
		self.assertEqual(ids["trace_id"], parent.trace_id)
		self.assertEqual(ids["parent_span_id"], parent.span_id)

	def test_trace_id_is_server_owned(self):
		from huf.ai.flow import engine

		flow_ids = _make_flows(self)
		run = engine.create_flow_run(flow_ids["parent"], ignore_permissions=True)
		run.reload()
		run.trace_id = new_trace_id()
		with self.assertRaises(frappe.PermissionError):
			run.save(ignore_permissions=True)


def _flow_run_as_agent_run():
	ids = propagation.child_ids()
	doc = frappe.get_doc({"doctype": "Agent Run", "status": "Started", "prompt": "p", **ids})
	return doc.insert(ignore_permissions=True)


def _make_flows(test):
	from huf.ai.flow.tests.test_flow_draft_validation import finished_flow

	out = {}
	for key in ("parent", "child"):
		flow = frappe.get_doc(
			{
				"doctype": "Flow Definition",
				"flow_id": f"_test-t03pr2-{key}-{frappe.generate_hash(length=6)}",
				"flow_name": f"T03PR2 {key}",
				"status": "Draft",
				"definition_json": "{}",
			}
		)
		flow.flags.ignore_validate = True
		flow.insert(ignore_permissions=True)
		frappe.db.set_value(
			"Flow Definition", flow.name, {"definition_json": json.dumps(finished_flow()), "status": "Active"}
		)
		out[key] = flow.name
	return out
