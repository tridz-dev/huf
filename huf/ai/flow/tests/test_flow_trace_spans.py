"""Nested trace spans for flow steps and subflows (T05-PR12).

Spans are in-process (see ``huf.ai.observability.context``): these tests check the ids a step result carries,
the per-run sampling cap, and that a disabled observability switch changes nothing.
"""

from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from huf.ai.flow import engine as flow_engine
from huf.ai.observability import context as trace_context
from huf.ai.observability.ids import is_valid_span_id, is_valid_trace_id


class _Run:
	"""A stand-in for an Agent Flow Run document: only the attributes the span helpers read."""

	def __init__(self, name="RUN-0001"):
		self.name = name


def _ok_executor(*_args, **_kwargs):
	return {"status": "success", "output": {"ok": True}}


class TestStepSpan(IntegrationTestCase):
	def test_step_result_carries_span_ids_when_enabled(self):
		run = _Run()
		with patch.object(trace_context, "is_enabled", return_value=True):
			with trace_context.start_span("flow_run", run.name) as root:
				with flow_engine._step_span(run, {"id": "n1", "type": "transform"}) as span:
					result = flow_engine._with_step_trace({"status": "success"}, span)
		self.assertEqual(result["status"], "success")
		self.assertTrue(is_valid_trace_id(result["trace"]["trace_id"]))
		self.assertTrue(is_valid_span_id(result["trace"]["span_id"]))
		self.assertEqual(result["trace"]["trace_id"], root.trace_id)
		self.assertEqual(result["trace"]["parent_span_id"], root.span_id)

	def test_disabled_observability_leaves_result_untouched(self):
		run = _Run()
		with patch.object(trace_context, "is_enabled", return_value=False):
			with flow_engine._step_span(run, {"id": "n1", "type": "transform"}) as span:
				result = flow_engine._with_step_trace({"status": "success", "output": 1}, span)
		self.assertEqual(result, {"status": "success", "output": 1})
		self.assertNotIn("trace", result)

	def test_non_dict_result_is_returned_as_is(self):
		with patch.object(trace_context, "is_enabled", return_value=True):
			with trace_context.start_span("flow_step", "n1") as span:
				self.assertEqual(flow_engine._with_step_trace(None, span), None)

	def test_sampling_cap_stops_spans_for_a_run_after_the_limit(self):
		run = _Run()
		run._trace_step_spans = flow_engine.STEP_SPAN_LIMIT
		with patch.object(trace_context, "is_enabled", return_value=True):
			with flow_engine._step_span(run, {"id": "n1", "type": "transform"}) as span:
				result = flow_engine._with_step_trace({"status": "success"}, span)
		self.assertNotIn("trace", result)

	def test_sampling_counts_spans_per_run_document(self):
		run = _Run()
		with patch.object(trace_context, "is_enabled", return_value=True):
			for _ in range(3):
				with flow_engine._step_span(run, {"id": "n", "type": "transform"}):
					pass
		self.assertEqual(run._trace_step_spans, 3)

	def test_no_flow_run_is_never_traced(self):
		with patch.object(trace_context, "is_enabled", return_value=True):
			with flow_engine._step_span(None, {"id": "n1"}) as span:
				self.assertFalse(span.is_recording)

	def test_execute_node_wraps_executor_and_nests_under_parent(self):
		run = _Run()
		node = {"id": "n1", "type": "transform", "config": {}}
		with (
			patch.dict(flow_engine._NODE_EXECUTORS, {"transform": _ok_executor}),
			patch.object(flow_engine, "test_gate") as gate,
			patch.object(trace_context, "is_enabled", return_value=True),
			patch.object(flow_engine, "is_turned_off", return_value=False),
		):
			gate.is_test_run.return_value = False
			with trace_context.start_span("flow_run", run.name) as root:
				result = flow_engine._execute_node(run, node, {})
		self.assertEqual(result["output"], {"ok": True})
		self.assertEqual(result["trace"]["parent_span_id"], root.span_id)

	def test_template_error_still_yields_failed_result_with_trace(self):
		from huf.ai.graph.templates import TemplateError

		def _bad(*_args, **_kwargs):
			raise TemplateError("bad template")

		run = _Run()
		node = {"id": "n1", "type": "transform", "config": {}}
		with (
			patch.dict(flow_engine._NODE_EXECUTORS, {"transform": _bad}),
			patch.object(flow_engine, "test_gate") as gate,
			patch.object(trace_context, "is_enabled", return_value=True),
			patch.object(flow_engine, "is_turned_off", return_value=False),
		):
			gate.is_test_run.return_value = False
			result = flow_engine._execute_node(run, node, {})
		self.assertEqual(result["status"], "failed")
		self.assertIn("trace", result)

	def test_child_run_ids_join_the_subflow_span(self):
		from huf.ai.observability import propagation

		with patch.object(trace_context, "is_enabled", return_value=True):
			with trace_context.start_span("flow_run", "RUN-0001") as root:
				with trace_context.start_span("flow_subflow", "child-flow") as subflow:
					ids = propagation.child_ids()
		self.assertEqual(ids["trace_id"], root.trace_id)
		self.assertEqual(ids["parent_span_id"], subflow.span_id)
