import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.observability import context
from huf.ai.observability.ids import TRACE_FIELDS, new_span_id, new_trace_id

TRACED = ("Agent Run", "Agent Flow Run", "Agent Tool Call", "Agent Procedure Run")


class TestTraceFields(IntegrationTestCase):
	def test_schema_fields_hidden_readonly_no_copy(self):
		for doctype in TRACED:
			meta = frappe.get_meta(doctype)
			for fieldname in TRACE_FIELDS:
				df = meta.get_field(fieldname)
				self.assertIsNotNone(df, f"{doctype}.{fieldname}")
				self.assertTrue(df.hidden and df.read_only and df.no_copy, f"{doctype}.{fieldname}")
				self.assertEqual(bool(df.search_index), fieldname == "trace_id")
				self.assertTrue(frappe.db.has_column(doctype, fieldname))

	def test_trace_id_index_exists(self):
		for doctype in TRACED:
			rows = frappe.db.sql(f"show index from `tab{doctype}` where Column_name='trace_id'")
			self.assertTrue(rows, doctype)

	def test_patch_idempotent(self):
		from huf.patches.v1 import add_trace_ids_indexes

		add_trace_ids_indexes.execute()
		add_trace_ids_indexes.execute()

	def test_settings_defaults(self):
		meta = frappe.get_meta("Agent Settings")
		expected = {
			"observability_enabled": "1",
			"observability_span_sample_rate": "1",
			"trust_inbound_traceparent": "0",
			"otel_capture_content": "0",
			"otel_enabled": "0",
		}
		for fieldname, default in expected.items():
			self.assertEqual(str(meta.get_field(fieldname).default), default, fieldname)
		self.assertEqual(meta.get_field("otel_headers").fieldtype, "Password")
		self.assertIn(context.is_enabled(), (True, False))

	def test_insert_with_ids_and_guard(self):
		ids = {"trace_id": new_trace_id(), "span_id": new_span_id(), "parent_span_id": new_span_id()}
		doc = frappe.get_doc({"doctype": "Agent Tool Call", "tool": "t", **ids}).insert(
			ignore_permissions=True
		)
		self.assertEqual(frappe.db.get_value("Agent Tool Call", doc.name, "trace_id"), ids["trace_id"])

		doc.reload()
		doc.trace_id = new_trace_id()
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)

		doc.reload()
		doc.parent_span_id = None
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)

	def test_empty_ids_may_be_filled_and_old_rows_unaffected(self):
		doc = frappe.get_doc({"doctype": "Agent Tool Call", "tool": "t"}).insert(ignore_permissions=True)
		self.assertFalse(doc.trace_id)
		doc.tool = "t2"
		doc.save(ignore_permissions=True)
		doc.trace_id = new_trace_id()
		doc.save(ignore_permissions=True)

	def test_copy_does_not_carry_ids(self):
		doc = frappe.get_doc({"doctype": "Agent Tool Call", "tool": "t", "trace_id": new_trace_id()})
		self.assertFalse(frappe.copy_doc(doc, ignore_no_copy=False).trace_id)

	def test_disabled_flag_from_settings(self):
		frappe.db.set_single_value("Agent Settings", "observability_enabled", 0)
		frappe.clear_cache(doctype="Agent Settings")
		try:
			self.assertFalse(context.is_enabled())
			with context.start_span("x") as span:
				self.assertIs(span, context.NULL_SPAN)
		finally:
			frappe.db.set_single_value("Agent Settings", "observability_enabled", 1)
			frappe.clear_cache(doctype="Agent Settings")
		self.assertTrue(context.is_enabled())

	def test_new_doc_guard_runs_no_queries(self):
		from huf.ai.observability.guard import guard_trace_fields

		doc = frappe.get_doc({"doctype": "Agent Tool Call", "tool": "t"})
		before = frappe.db.sql
		calls = []
		frappe.db.sql = lambda *a, **k: calls.append(a) or before(*a, **k)
		try:
			guard_trace_fields(doc)
		finally:
			frappe.db.sql = before
		self.assertEqual(calls, [])
