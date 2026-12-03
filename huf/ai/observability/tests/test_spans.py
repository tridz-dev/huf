import json
import time
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.observability import context, spans

DT = "Agent Trace Span"


def _rows(trace_id):
	return frappe.get_all(DT, filters={"trace_id": trace_id}, fields=["*"], order_by="started_at asc")


class TestAgentTraceSpan(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(DT)
		self._rate = frappe.db.get_single_value("Agent Settings", "observability_span_sample_rate")

	def tearDown(self):
		frappe.db.set_single_value("Agent Settings", "observability_span_sample_rate", self._rate or 1)
		frappe.db.set_single_value("Agent Settings", "observability_enabled", 1)
		frappe.db.delete(DT)
		frappe.cache().delete_value("Agent Settings")

	def _set(self, field, value):
		frappe.db.set_single_value("Agent Settings", field, value)
		frappe.clear_cache(doctype="Agent Settings")

	def test_recorded_span_roundtrip_and_parenting(self):
		with context.start_span("agent_run", "root") as root:
			with spans.recorded_span("ssh_exec", "x", {"command": "ls -la", "host_alias": "h"}) as s:
				pass
		row = _rows(root.trace_id)[0]
		self.assertEqual(row.span_id, s.span_id)
		self.assertEqual(row.parent_span_id, root.span_id)
		self.assertEqual(row.kind, "ssh_exec")
		self.assertEqual(row.status, "ok")
		attrs = json.loads(row.attrs)
		self.assertEqual(attrs["host_alias"], "h")
		self.assertNotIn("command", attrs)
		self.assertEqual(attrs["command_len"], 6)

	def test_exception_marks_error_and_persists_and_reraises(self):
		with context.start_span("agent_run", "root") as root:
			with self.assertRaises(ValueError):
				with spans.recorded_span("docker_exec", "boom"):
					raise ValueError("x")
		row = _rows(root.trace_id)[0]
		self.assertEqual(row.status, "error")

	def test_sampling_drops_ok_keeps_error(self):
		self._set("observability_span_sample_rate", 0)
		with context.start_span("agent_run", "root") as root:
			with spans.recorded_span("ssh_exec", "ok"):
				pass
			with self.assertRaises(RuntimeError):
				with spans.recorded_span("ssh_exec", "bad"):
					raise RuntimeError
			spans.record_span("llm_call", "m", time.time(), time.time(), status="cancelled")
		rows = _rows(root.trace_id)
		self.assertEqual(sorted(r.status for r in rows), ["cancelled", "error"])

	def test_disabled_writes_nothing(self):
		self._set("observability_enabled", 0)
		with spans.recorded_span("ssh_exec", "x") as s:
			self.assertFalse(s.is_recording)
		self.assertIsNone(spans.record_span("llm_call", "m", 1.0, 2.0))
		self.assertEqual(frappe.db.count(DT), 0)

	def test_llm_round_span_has_counts_no_text(self):
		with context.start_span("agent_run", "root") as root:
			spans.record_llm_round(
				{"agent_run_id": None}, model="gpt-x", started_at=time.time() - 0.5, ended_at=time.time(),
				usage={"input_tokens": 10, "output_tokens": 3, "cache_read_tokens": 2}, cost=0.01,
				finish_reason="stop", stream=True,
			)
		row = _rows(root.trace_id)[0]
		a = json.loads(row.attrs)
		self.assertEqual((a["input_tokens"], a["output_tokens"], a["cached_tokens"]), (10, 3, 2))
		self.assertTrue(a["stream"])
		self.assertGreaterEqual(row.duration_ms or 0, 0)

	def test_flush_failure_never_raises(self):
		with patch.object(frappe.db, "bulk_insert", side_effect=RuntimeError("db down")):
			with context.start_span("agent_run", "root"):
				with spans.recorded_span("ssh_exec", "x"):
					pass

	def test_spans_written_before_failure_persist(self):
		with context.start_span("agent_run", "root") as root:
			with spans.recorded_span("ssh_exec", "first"):
				pass
			try:
				with spans.recorded_span("ssh_exec", "second"):
					raise RuntimeError
			except RuntimeError:
				pass
		self.assertEqual(len(_rows(root.trace_id)), 2)

	def test_span_doctype_permissions_and_append_only(self):
		meta = frappe.get_meta(DT)
		roles = {p.role: p for p in meta.permissions}
		self.assertFalse(any(p.create or p.write or p.delete for p in roles.values()))
		self.assertNotIn("Huf User", roles)
		with context.start_span("agent_run", "root") as root:
			spans.record_span("llm_call", "m", 1.0, 2.0)
		doc = frappe.get_doc(DT, _rows(root.trace_id)[0].name)
		doc.span_name = "tamper"
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)

	def test_denied_for_plain_user(self):
		self.assertFalse(frappe.has_permission(DT, "read", user="Guest"))

	def test_knowledge_search_records_span_without_query_text(self):
		from huf.ai.knowledge import retriever

		with context.start_span("agent_run", "root") as root:
			out = retriever.knowledge_search("my private question", knowledge_source="does-not-exist")
		self.assertEqual(out, [])
		row = _rows(root.trace_id)[0]
		a = json.loads(row.attrs)
		self.assertEqual(row.kind, "knowledge_retrieval")
		self.assertEqual(a["result_count"], 0)
		self.assertEqual(a["query_len"], 19)
		self.assertNotIn("private", row.attrs)

	def test_docker_span_without_argv(self):
		from huf.ai.tools import docker_execution

		with context.start_span("agent_run", "root") as root:
			res = docker_execution.handle_action(action="bogus_action", command="cat /etc/shadow")
		self.assertFalse(res["success"])
		row = _rows(root.trace_id)[0]
		self.assertEqual(row.kind, "docker_exec")
		self.assertEqual(row.status, "error")
		self.assertNotIn("shadow", row.attrs)

	def test_decision_call_stamped_with_trace_ids(self):
		from huf.ai.decision import telemetry

		with context.start_span("agent_run", "root") as root:
			ids = telemetry._trace_ids()
		self.assertEqual(ids["trace_id"], root.trace_id)
		self.assertEqual(ids["parent_span_id"], root.span_id)
		meta = frappe.get_meta("Decision Call")
		for f in ("trace_id", "span_id", "parent_span_id"):
			self.assertTrue(meta.get_field(f).read_only)


class TestSshSpan(IntegrationTestCase):
	def test_ssh_job_span_no_command_text(self):
		from huf.ai.tools import ssh_execution

		frappe.db.delete(DT)
		with context.start_span("agent_run", "root") as root, patch.object(ssh_execution, "_execute_job"):
			ssh_execution.execute_job("missing-call", "cat /etc/passwd", {"limits": {}}, connection_name="box")
		row = _rows(root.trace_id)[0]
		self.assertEqual(row.kind, "ssh_exec")
		self.assertEqual(json.loads(row.attrs)["host_alias"], "box")
		self.assertNotIn("passwd", row.attrs)
		frappe.db.delete(DT)


class TestRecordedSpanInsideExceptHandler(IntegrationTestCase):
	def test_ok_span_inside_except_block_stays_ok(self):
		frappe.db.delete(DT)
		with context.start_span("agent_run", "root") as root:
			try:
				raise ValueError("handled")
			except ValueError:
				with spans.recorded_span("ssh_exec", "in-handler"):
					pass
		self.assertEqual(_rows(root.trace_id)[0].status, "ok")
		frappe.db.delete(DT)


class TestMcpSpan(IntegrationTestCase):
	def test_mcp_call_span_has_hash_not_args_and_error_status(self):
		import asyncio
		from unittest.mock import AsyncMock

		from huf.ai import mcp_client

		frappe.db.delete(DT)
		with patch.object(frappe, "has_permission", return_value=True), patch.object(
			frappe, "get_doc", return_value=frappe._dict()
		), patch.object(
			mcp_client, "_execute_mcp_tool_via_sdk", new=AsyncMock(return_value={"error": "boom", "success": False})
		):
			with context.start_span("agent_run", "root") as root:
				asyncio.run(mcp_client.execute_mcp_tool("S", "t", {"q": "secret text"}))
		row = _rows(root.trace_id)[0]
		self.assertEqual((row.kind, row.status, row.parent_span_id), ("mcp_call", "error", root.span_id))
		attrs = json.loads(row.attrs)
		self.assertNotIn("secret text", row.attrs)
		self.assertEqual(attrs["tool"], "t")
		frappe.db.delete(DT)
