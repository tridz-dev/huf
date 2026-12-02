import importlib.util
import json
import time
import unittest
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.observability import otel_export as ox
from huf.ai.observability.ids import new_span_id, new_trace_id

HAS_OTEL = importlib.util.find_spec("opentelemetry.sdk") is not None and importlib.util.find_spec(
	"opentelemetry.exporter.otlp.proto.http"
) is not None
DT = "Agent Trace Span"
PUBLIC = lambda host, port: [(2, 1, 6, "", ("93.184.216.34", 0))]  # noqa: E731


def _row(**kw):
	row = {
		"name": frappe.generate_hash(length=10), "trace_id": new_trace_id(), "span_id": new_span_id(),
		"parent_span_id": new_span_id(), "kind": "llm_call", "span_name": "openai/gpt-4o", "status": "ok",
		"started_at": frappe.utils.now_datetime() - timedelta(seconds=2), "ended_at": frappe.utils.now_datetime(),
		"attrs": {"model": "openai/gpt-4o", "input_tokens": 10, "output_tokens": 5, "finish_reason": "stop"},
	}
	row.update(kw)
	return row


class Collect:
	def __init__(self, ok=True):
		self.ok, self.spans = ok, []

	def export(self, spans):
		from opentelemetry.sdk.trace.export import SpanExportResult

		self.spans.extend(spans)
		return SpanExportResult.SUCCESS if self.ok else SpanExportResult.FAILURE


@unittest.skipUnless(HAS_OTEL, "optional huf[otel] extra not installed")
class TestOtelMapping(IntegrationTestCase):
	def test_genai_attributes(self):
		a = ox.map_attributes(_row(), False)
		self.assertEqual(a["gen_ai.operation.name"], "chat")
		self.assertEqual(a["gen_ai.request.model"], "openai/gpt-4o")
		self.assertEqual(a["gen_ai.system"], "openai")
		self.assertEqual(a["gen_ai.usage.input_tokens"], 10)
		self.assertEqual(a["gen_ai.usage.output_tokens"], 5)
		self.assertEqual(a["gen_ai.response.finish_reasons"], ["stop"])

	def test_tool_and_huf_namespace(self):
		a = ox.map_attributes(_row(kind="mcp_call", agent_run="RUN-1", flow_node_id="n1", attrs={"tool_name": "search"}), False)
		self.assertEqual(a["gen_ai.tool.name"], "search")
		self.assertEqual(a["gen_ai.operation.name"], "execute_tool")
		self.assertEqual(a["huf.agent_run"], "RUN-1")
		self.assertEqual(a["huf.flow_node_id"], "n1")

	def test_content_dropped_by_default_and_secrets_always(self):
		attrs = {"command": "rm -rf /secret", "query": "who is X", "api_key": "k", "headers": {"a": "b"}, "host": "h"}
		off = json.dumps(ox.map_attributes(_row(kind="ssh_exec", attrs=attrs), False))
		self.assertNotIn("rm -rf", off)
		self.assertNotIn("who is X", off)
		self.assertIn("huf.attr.command_len", off)
		on = ox.map_attributes(_row(kind="ssh_exec", attrs=attrs), True)
		self.assertEqual(on["huf.attr.command"], "rm -rf /secret")
		self.assertFalse([k for k in on if "api_key" in k or "headers" in k])

	def test_stored_json_string_attrs(self):
		self.assertEqual(ox.map_attributes(_row(attrs=json.dumps({"model": "m"})), False)["gen_ai.request.model"], "m")
		self.assertIn("huf.span.kind", ox.map_attributes(_row(attrs="not json"), False))

	def test_sampling_errors_always_and_per_trace(self):
		self.assertTrue(ox.keep_for_export(_row(status="error"), 0))
		self.assertFalse(ox.keep_for_export(_row(), 0))
		r = _row()
		self.assertEqual(ox.keep_for_export(r, 0.5), ox.keep_for_export({**r, "span_id": new_span_id()}, 0.5))

	def test_id_parity_in_memory_exporter(self):
		from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

		row = _row()
		mem = InMemorySpanExporter()
		mem.export([ox.build_readable_span(row)])
		span = mem.get_finished_spans()[0]
		self.assertEqual(format(span.context.trace_id, "032x"), row["trace_id"])
		self.assertEqual(format(span.context.span_id, "016x"), row["span_id"])
		self.assertEqual(format(span.parent.span_id, "016x"), row["parent_span_id"])
		self.assertNotIn("prompt", json.dumps(dict(span.attributes)))

	def test_headers(self):
		self.assertEqual(ox.parse_headers("a=b, c=d=e"), {"a": "b", "c": "d=e"})
		self.assertEqual(ox.parse_headers('{"x": 1}'), {"x": "1"})
		self.assertEqual(ox.parse_headers(None), {})
		self.assertEqual(ox.mask_headers({"Authorization": "Bearer z"}), {"Authorization": "***"})


class TestOtelEndpointSSRF(IntegrationTestCase):
	def test_rejects_internal_targets(self):
		for url in (
			"http://127.0.0.1:4318", "http://localhost:4318", "https://10.0.0.5/v1", "http://192.168.1.1",
			"http://172.16.0.1", "http://169.254.169.254/latest", "http://[::1]:4318", "http://[::ffff:127.0.0.1]/",
			"http://0.0.0.0", "ftp://example.com", "file:///etc/passwd", "", "http://user:pw@example.com",
			"http://metadata.google.internal", "http://host.localhost",
		):
			with self.subTest(url=url), self.assertRaises(ox.EndpointRejected):
				ox.validate_endpoint(url, resolver=PUBLIC)

	def test_rejects_dns_to_private(self):
		with self.assertRaises(ox.EndpointRejected):
			ox.validate_endpoint("https://evil.example.com", resolver=lambda h, p: [(2, 1, 6, "", ("10.1.1.1", 0))])

	def test_unresolvable_rejected_and_public_ok(self):
		def boom(h, p):
			raise OSError

		with self.assertRaises(ox.EndpointRejected):
			ox.validate_endpoint("https://nope.example.com", resolver=boom)
		self.assertEqual(ox.validate_endpoint("https://otel.example.com/v1/traces", resolver=PUBLIC), "https://otel.example.com/v1/traces")


@unittest.skipUnless(HAS_OTEL, "optional huf[otel] extra not installed")
class TestOtelExportJob(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(DT)
		self._saved = {f: frappe.db.get_single_value("Agent Settings", f) for f in ("otel_enabled", "otel_endpoint", "otel_sample_rate", "otel_capture_content")}
		for f, v in (("otel_enabled", 1), ("otel_endpoint", "https://otel.example.com"), ("otel_sample_rate", 1), ("otel_capture_content", 0)):
			frappe.db.set_single_value("Agent Settings", f, v)
		frappe.clear_cache(doctype="Agent Settings")
		frappe.cache().delete_value(ox._BACKOFF_KEY)
		self._p = patch.object(ox, "_resolve", PUBLIC)
		self._p.start()

	def tearDown(self):
		self._p.stop()
		for f, v in self._saved.items():
			frappe.db.set_single_value("Agent Settings", f, v or 0)
		frappe.cache().delete_value(ox._BACKOFF_KEY)
		frappe.db.delete(DT)
		frappe.clear_cache(doctype="Agent Settings")

	def _insert(self, **kw):
		doc = frappe.get_doc({"doctype": DT, **{k: v for k, v in _row(**kw).items() if k != "name"}, "attrs": json.dumps(_row(**kw)["attrs"])})
		return doc.insert(ignore_permissions=True)

	def test_disabled_is_noop(self):
		frappe.db.set_single_value("Agent Settings", "otel_enabled", 0)
		frappe.clear_cache(doctype="Agent Settings")
		self._insert()
		c = Collect()
		self.assertEqual(ox.export_spans(exporter=c)["status"], "disabled")
		self.assertEqual(c.spans, [])

	def test_export_marks_exported_and_is_idempotent(self):
		d = self._insert()
		c = Collect()
		self.assertEqual(ox.export_spans(exporter=c)["exported"], 1)
		self.assertTrue(frappe.db.get_value(DT, d.name, "exported_at"))
		self.assertEqual(ox.export_spans(exporter=c)["status"], "idle")
		self.assertEqual(len(c.spans), 1)

	def test_collector_failure_keeps_rows_pending_and_backs_off(self):
		d = self._insert()
		self.assertEqual(ox.export_spans(exporter=Collect(ok=False))["status"], "error")
		self.assertFalse(frappe.db.get_value(DT, d.name, "exported_at"))
		c = Collect()
		self.assertEqual(ox.export_spans(exporter=c)["status"], "backoff")
		frappe.cache().delete_value(ox._BACKOFF_KEY)
		self.assertEqual(ox.export_spans(exporter=c)["exported"], 1)

	def test_exporter_exception_never_raises(self):
		class Boom:
			def export(self, spans):
				raise ConnectionError("down")

		self._insert()
		self.assertEqual(ox.export_spans(exporter=Boom())["status"], "error")

	def test_unsampled_rows_marked_but_not_sent(self):
		frappe.db.set_single_value("Agent Settings", "otel_sample_rate", 0)
		frappe.clear_cache(doctype="Agent Settings")
		ok, bad = self._insert(), self._insert(status="error")
		c = Collect()
		r = ox.export_spans(exporter=c)
		self.assertEqual((r["exported"], r["skipped"]), (1, 1))
		self.assertTrue(frappe.db.get_value(DT, ok.name, "exported_at"))
		self.assertEqual(format(c.spans[0].context.span_id, "016x"), bad.span_id)

	def test_private_endpoint_blocked_before_export(self):
		frappe.db.set_single_value("Agent Settings", "otel_endpoint", "http://169.254.169.254/")
		frappe.clear_cache(doctype="Agent Settings")
		d = self._insert()
		c = Collect()
		self.assertEqual(ox.export_spans(exporter=c)["status"], "endpoint_rejected")
		self.assertEqual(c.spans, [])
		self.assertFalse(frappe.db.get_value(DT, d.name, "exported_at"))

	def test_missing_sdk_import_guard(self):
		self._insert()
		real = __import__

		def fake(name, *a, **k):
			if name.startswith("opentelemetry"):
				raise ImportError(name)
			return real(name, *a, **k)

		with patch("builtins.__import__", side_effect=fake):
			self.assertEqual(ox.export_spans()["status"], "unavailable")

	def test_enqueue_noop_when_disabled(self):
		frappe.db.set_single_value("Agent Settings", "otel_enabled", 0)
		frappe.clear_cache(doctype="Agent Settings")
		with patch.object(frappe, "enqueue") as enq:
			ox.enqueue_export()
		enq.assert_not_called()
		frappe.db.set_single_value("Agent Settings", "otel_enabled", 1)
		frappe.clear_cache(doctype="Agent Settings")
		with patch.object(frappe, "enqueue") as enq:
			ox.enqueue_export()
		enq.assert_called_once()

	def test_lag_metric(self):
		self.assertIsNone(ox.lag_seconds())
		self._insert()
		self.assertGreaterEqual(ox.lag_seconds(), 0)
