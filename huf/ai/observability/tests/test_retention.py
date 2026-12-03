import time
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai.observability import retention
from huf.ai.observability.ids import new_span_id, new_trace_id

SPAN = "Agent Trace Span"
OLD = add_to_date(now_datetime(), days=-90)
NEW = now_datetime()


def _span(trace_id, started_at, status="ok"):
	doc = frappe.get_doc(
		{
			"doctype": SPAN,
			"trace_id": trace_id,
			"span_id": new_span_id(),
			"kind": "llm_call",
			"span_name": "t",
			"status": status,
			"started_at": started_at,
			"ended_at": started_at,
			"duration_ms": 1,
		}
	)
	doc.insert(ignore_permissions=True, ignore_mandatory=True)
	return doc.name


class TestTraceSpanRetention(IntegrationTestCase):
	def setUp(self):
		frappe.db.delete(SPAN)
		self.trace = new_trace_id()

	def tearDown(self):
		frappe.db.delete(SPAN)
		frappe.db.commit()

	def _count(self):
		return frappe.db.count(SPAN, {"trace_id": self.trace})

	def test_prunes_only_rows_older_than_window(self):
		for _ in range(3):
			_span(self.trace, OLD)
		_span(self.trace, NEW)
		deleted = retention.prune_trace_spans(days=30)
		self.assertEqual(deleted, 3)
		self.assertEqual(self._count(), 1)

	def test_zero_days_disables_pruning(self):
		_span(self.trace, OLD)
		self.assertEqual(retention.prune_trace_spans(days=0), 0)
		self.assertEqual(self._count(), 1)

	def test_error_spans_pruned_too_by_age(self):
		_span(self.trace, OLD, status="error")
		self.assertEqual(retention.prune_trace_spans(days=30), 1)

	def test_batches_commit_and_terminate(self):
		for _ in range(5):
			_span(self.trace, OLD)
		with patch.object(retention.frappe.db, "commit", wraps=frappe.db.commit) as commit:
			deleted = retention.prune_trace_spans(days=30, batch_size=2, max_batches=10)
		self.assertEqual(deleted, 5)
		self.assertGreaterEqual(commit.call_count, 3)
		self.assertEqual(self._count(), 0)

	def test_max_batches_bounds_one_run(self):
		for _ in range(5):
			_span(self.trace, OLD)
		deleted = retention.prune_trace_spans(days=30, batch_size=2, max_batches=1)
		self.assertEqual(deleted, 2)
		self.assertEqual(self._count(), 3)

	def test_never_touches_agent_run_rows(self):
		runs = frappe.db.count("Agent Run")
		_span(self.trace, OLD)
		retention.prune_trace_spans(days=30)
		self.assertEqual(frappe.db.count("Agent Run"), runs)

	def test_config_default_and_override(self):
		with patch.object(frappe, "conf", {}):
			self.assertEqual(retention.retention_days(), retention.DEFAULT_RETENTION_DAYS)
		with patch.object(frappe, "conf", {retention.CONF_KEY: 7}):
			self.assertEqual(retention.retention_days(), 7)
		with patch.object(frappe, "conf", {retention.CONF_KEY: "0"}):
			self.assertEqual(retention.retention_days(), 0)

	def test_scheduler_registered_in_daily(self):
		from huf import hooks

		self.assertIn("huf.ai.observability.retention.prune_trace_spans", hooks.scheduler_events["daily"])


class TestTraceIdBackfill(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def _legacy_run(self, flow_run=None):
		run = frappe.get_doc(
			{"doctype": "Agent Run", "status": "Success", "flow_run": flow_run, "trace_id": None}
		)
		run.insert(ignore_permissions=True, ignore_mandatory=True)
		frappe.db.set_value("Agent Run", run.name, "trace_id", None, update_modified=False)
		return run.name

	def test_dry_run_writes_nothing(self):
		name = self._legacy_run()
		result = retention.backfill_trace_ids(dry_run=True)
		self.assertTrue(result["dry_run"])
		self.assertFalse(frappe.db.get_value("Agent Run", name, "trace_id"))

	def test_dry_run_terminates_across_batches(self):
		for _ in range(3):
			self._legacy_run()
		result = retention.backfill_trace_ids(batch_size=2, dry_run=True)
		self.assertGreaterEqual(result["batches"], 2)
		self.assertGreaterEqual(result["stamped"], 3)

	def test_stamps_and_is_resumable(self):
		name = self._legacy_run()
		first = retention.backfill_trace_ids(max_batches=1)
		self.assertGreaterEqual(first["stamped"], 1)
		trace = frappe.db.get_value("Agent Run", name, "trace_id")
		self.assertEqual(len(trace), 32)
		second = retention.backfill_trace_ids()
		self.assertEqual(frappe.db.get_value("Agent Run", name, "trace_id"), trace)
		self.assertIsInstance(second["stamped"], int)

	def test_does_not_overwrite_existing_trace(self):
		name = self._legacy_run()
		frappe.db.set_value("Agent Run", name, "trace_id", "a" * 32, update_modified=False)
		retention.backfill_trace_ids()
		self.assertEqual(frappe.db.get_value("Agent Run", name, "trace_id"), "a" * 32)


class TestSpanWritePerfGuard(IntegrationTestCase):
	"""Needs a bench: bulk write of a run's worth of span rows must stay cheap."""

	def test_bulk_span_write_within_budget(self):
		frappe.db.delete(SPAN, {"trace_id": ["like", "f%"]})
		trace = "f" * 32
		started = time.time()
		rows = [
			[
				frappe.generate_hash(length=10),
				trace,
				new_span_id(),
				None,
				"llm_call",
				"s",
				"ok",
				None,
				NEW,
				NEW,
				1,
				None,
				None,
				None,
				"{}",
				NEW,
				NEW,
				"Administrator",
				"Administrator",
				0,
				0,
			]
			for _ in range(500)
		]
		fields = [
			"name",
			"trace_id",
			"span_id",
			"parent_span_id",
			"kind",
			"span_name",
			"status",
			"error_code",
			"started_at",
			"ended_at",
			"duration_ms",
			"agent_run",
			"flow_run",
			"flow_node_id",
			"attrs",
			"creation",
			"modified",
			"modified_by",
			"owner",
			"docstatus",
			"idx",
		]
		frappe.db.bulk_insert(SPAN, fields, rows, ignore_duplicates=True)
		elapsed = time.time() - started
		self.assertEqual(frappe.db.count(SPAN, {"trace_id": trace}), 500)
		self.assertLess(elapsed, 10, "500 span rows should bulk insert well under 10s")
		frappe.db.delete(SPAN, {"trace_id": trace})
		frappe.db.commit()
