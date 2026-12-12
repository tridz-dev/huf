import threading
import unittest
from unittest.mock import patch

from huf.ai.observability import context
from huf.ai.observability.context import NULL_SPAN, current, from_carrier, start_span, to_carrier, use_carrier
from huf.ai.observability.ids import (
	format_traceparent,
	is_valid_span_id,
	is_valid_trace_id,
	new_span_id,
	new_trace_id,
	parse_traceparent,
)


class TestIds(unittest.TestCase):
	def test_format_and_uniqueness(self):
		traces = {new_trace_id() for _ in range(500)}
		spans = {new_span_id() for _ in range(500)}
		self.assertEqual(len(traces), 500)
		self.assertEqual(len(spans), 500)
		self.assertTrue(all(is_valid_trace_id(t) for t in traces))
		self.assertTrue(all(is_valid_span_id(s) for s in spans))

	def test_invalid_ids_rejected(self):
		for bad in (None, "", "0" * 32, "A" * 32, "g" * 32, "a" * 31, 123):
			self.assertFalse(is_valid_trace_id(bad))
		self.assertFalse(is_valid_span_id("0" * 16))

	def test_traceparent_roundtrip(self):
		t, s = new_trace_id(), new_span_id()
		header = format_traceparent(t, s)
		self.assertEqual(header, f"00-{t}-{s}-01")
		self.assertEqual(parse_traceparent(header), {"trace_id": t, "parent_span_id": s, "sampled": True})
		self.assertFalse(parse_traceparent(format_traceparent(t, s, sampled=False))["sampled"])
		self.assertEqual(parse_traceparent(header.upper())["trace_id"], t)

	def test_traceparent_malformed(self):
		t, s = new_trace_id(), new_span_id()
		for bad in (
			None,
			"",
			"garbage",
			f"ff-{t}-{s}-01",
			f"00-{t}-{s}-01-extra",
			f"00-{'0' * 32}-{s}-01",
			f"00-{t}-{'0' * 16}-01",
			f"00-{t[:-1]}-{s}-01",
		):
			self.assertIsNone(parse_traceparent(bad), bad)
		self.assertIsNotNone(parse_traceparent(f"01-{t}-{s}-01-future"))
		with self.assertRaises(ValueError):
			format_traceparent("x", s)


class TestTraceContext(unittest.TestCase):
	def setUp(self):
		p = patch.object(context, "is_enabled", return_value=True)
		p.start()
		self.addCleanup(p.stop)

	def test_root_and_child(self):
		self.assertIsNone(current())
		with start_span("flow_run", "root") as root:
			self.assertIsNone(root.parent_span_id)
			self.assertIs(current(), root)
			with start_span("agent_run", "child") as child:
				self.assertEqual(child.trace_id, root.trace_id)
				self.assertEqual(child.parent_span_id, root.span_id)
			self.assertIs(current(), root)
		self.assertIsNone(current())
		self.assertIsNotNone(root.duration_ms)
		self.assertEqual(root.status, "ok")

	def test_error_marks_span_and_resets(self):
		with self.assertRaises(RuntimeError), start_span("tool_call") as span:
			raise RuntimeError("boom")
		self.assertEqual(span.status, "error")
		self.assertIsNone(current())

	def test_disabled_is_noop(self):
		with patch.object(context, "is_enabled", return_value=False), start_span("x") as span:
			self.assertIs(span, NULL_SPAN)
			self.assertIsNone(current())
			span.set_attr("k", "v")
			self.assertEqual(to_carrier(span), {})
		self.assertEqual(NULL_SPAN.attrs, {})

	def test_carrier_roundtrip(self):
		with start_span("flow_run") as root:
			carrier = to_carrier()
		self.assertEqual(set(carrier), {"trace_id", "parent_span_id", "traceparent"})
		parent = from_carrier(carrier)
		self.assertEqual((parent.trace_id, parent.span_id), (root.trace_id, root.span_id))
		with use_carrier(carrier), start_span("subflow") as child:
			self.assertEqual(child.trace_id, root.trace_id)
			self.assertEqual(child.parent_span_id, root.span_id)
		self.assertIsNone(current())
		self.assertIsNotNone(from_carrier(carrier["traceparent"]))
		self.assertIsNotNone(from_carrier({"trace_id": root.trace_id, "parent_span_id": root.span_id}))
		for bad in (None, {}, {"traceparent": "bad"}, {"trace_id": "x", "parent_span_id": "y"}, 5):
			self.assertIsNone(from_carrier(bad))

	def test_thread_isolation(self):
		seen = {}

		def worker(key):
			seen[key + "_before"] = current()
			with start_span("job", key) as span:
				seen[key] = span.trace_id
				seen[key + "_inner"] = current() is span

		with start_span("main") as main:
			threads = [threading.Thread(target=worker, args=(k,)) for k in ("a", "b")]
			for t in threads:
				t.start()
			for t in threads:
				t.join()
		self.assertNotEqual(seen["a"], seen["b"])
		self.assertNotEqual(seen["a"], main.trace_id)
		self.assertTrue(seen["a_inner"] and seen["b_inner"])
