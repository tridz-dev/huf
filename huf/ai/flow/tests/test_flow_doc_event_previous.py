"""on_update doc-event runs carry what the save changed, so "status became X" is not "status is X" (WF-SENDMSG)."""

import unittest
import uuid
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow import triggers
from huf.ai.flow.catalog import doc_changes
from huf.ai.graph.expressions import evaluate_bool, parse_expression
from huf.ai.graph.validator import validate_flow_graph

BECAME_CLOSED = "input['status'] == 'Closed' and input['_trigger']['previous']['status'] != 'Closed'"


def _graph(config: dict) -> dict:
	return {
		"schema_version": "1.0.0",
		"profile": "flow",
		"fingerprint": "b" * 64,
		"entry": "t",
		"nodes": [
			{"id": "t", "type": "trigger.doc-event", "config": config, "next": "c"},
			{"id": "c", "type": "condition", "config": {"expression": BECAME_CLOSED, "on_true": "end", "on_false": "end"}},
			{"id": "end", "type": "output", "config": {"value": "ok"}},
		],
		"contract": {
			"input_schema": {}, "output_schema": {}, "applies_when": [],
			"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
			"limits": {"max_nodes": 50, "max_rows": 10000, "max_output_bytes": 1000000, "max_parallel_calls": 4, "max_foreach_iterations": 200, "max_external_calls": 100, "max_writes": 10, "max_wall_time_ms": 60000, "fail_closed": True},
		},
	}


class TestChangeHelpers(unittest.TestCase):
	def test_changed_fields_ignores_bookkeeping_and_private_keys(self):
		before = {"status": "Open", "description": "a", "modified": "1", "_links": {"x": 1}}
		now = {"status": "Closed", "description": "a", "modified": "2", "_links": {"x": 2}, "priority": "High"}
		self.assertEqual(doc_changes.changed_fields(now, before), ["priority", "status"])

	def test_child_rows_compare_without_their_bookkeeping(self):
		before = {"items": [{"name": "r1", "qty": 1, "modified": "1"}]}
		self.assertEqual(doc_changes.changed_fields({"items": [{"name": "r1", "qty": 1, "modified": "2"}]}, before), [])
		self.assertEqual(doc_changes.changed_fields({"items": [{"name": "r1", "qty": 2, "modified": "2"}]}, before), ["items"])

	def test_watched_change(self):
		self.assertTrue(doc_changes.watched_change({}, ["description"]))  # no list: every update
		self.assertTrue(doc_changes.watched_change({"changed_fields": ["status"]}, ["status", "description"]))
		self.assertFalse(doc_changes.watched_change({"changed_fields": ["status"]}, ["description"]))
		self.assertFalse(doc_changes.watched_change({"changed_fields": ["status"]}, []))
		self.assertTrue(doc_changes.watched_change({"changed_fields": ["status"]}, None))  # created by this save

	def test_index_keeps_changed_fields_for_on_update_only(self):
		rows = [("F1", "o", _graph({"doctype": "ToDo", "event": "on_update", "changed_fields": ["status"]})),
			("F2", "o", _graph({"doctype": "ToDo", "event": "after_insert", "changed_fields": ["status"]}))]
		index = triggers.build_doc_event_index(rows)
		self.assertEqual(index["ToDo"]["on_update"][0]["changed_fields"], ["status"])
		self.assertNotIn("changed_fields", index["ToDo"]["after_insert"][0])

	def test_schema_takes_changed_fields_on_update_only(self):
		ok = validate_flow_graph(_graph({"doctype": "ToDo", "event": "on_update", "changed_fields": ["status"]}))
		self.assertTrue(ok.ok, ok.errors)
		for bad in ({"doctype": "ToDo", "event": "after_insert", "changed_fields": ["status"]},
				{"doctype": "ToDo", "event": "on_update", "changed_fields": []},
				{"doctype": "ToDo", "event": "on_update", "changed_fields": ["Bad Name"]}):
			self.assertFalse(validate_flow_graph(_graph(bad)).ok, bad)


class TestDocEventPrevious(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.entry = {"flow": "F-PREV", "owner": "Administrator", "node": "t"}
		self.index = {"ToDo": {"on_update": [self.entry]}}
		patches = [
			patch.object(triggers, "get_doc_event_index", side_effect=lambda: self.index),
			patch("huf.ai.flow.publish_guard.owner_may_fire_doc_event", return_value=True),
			patch("frappe.enqueue", side_effect=self._enqueue),
		]
		for p in patches:
			p.start()
			self.addCleanup(p.stop)
		self.runs = []

	def _enqueue(self, method, **kw):
		if method == "huf.ai.flow.triggers.run_trigger_job":
			self.runs.append(kw["payload"])

	def _todo(self):
		doc = frappe.get_doc({"doctype": "ToDo", "description": f"prev {uuid.uuid4().hex[:6]}", "status": "Open"}).insert()
		self.addCleanup(frappe.delete_doc, "ToDo", doc.name, force=True)
		return doc

	def _take(self):
		runs, self.runs = self.runs, []
		return runs

	def test_payload_carries_changed_fields_and_previous_values(self):
		doc = self._todo()
		(created,) = self._take()
		self.assertEqual((created["_trigger"]["is_new"], created["_trigger"]["changed"], created["_trigger"]["previous"]), (True, [], {}))

		old = doc.description
		doc.description = old + " edited"
		doc.save()
		(edit,) = self._take()
		self.assertEqual(edit["_trigger"]["changed"], ["description"])
		self.assertEqual((edit["_trigger"]["previous"]["description"], edit["_trigger"]["previous"]["status"]), (old, "Open"))
		self.assertEqual(edit["_trigger"]["previous"]["name"], doc.name)  # the whole document before the save
		self.assertFalse(edit["_trigger"]["is_new"])

		doc.status = "Closed"
		doc.save()
		(closed,) = self._take()
		self.assertEqual((closed["_trigger"]["changed"], closed["_trigger"]["previous"]["status"]), (["status"], "Open"))
		self.assertEqual(closed["status"], "Closed")

	def test_a_condition_tells_became_from_is(self):
		doc = self._todo()
		self._take()
		doc.status = "Closed"
		doc.save()
		doc.description = doc.description + " later edit"
		doc.save()
		became, later_edit = self._take()
		check = parse_expression(BECAME_CLOSED)
		self.assertTrue(evaluate_bool(check, {"input": became}))
		self.assertFalse(evaluate_bool(check, {"input": later_edit}))  # still Closed, but did not become Closed

	def test_created_at_the_value_counts_as_became(self):
		frappe.get_doc({"doctype": "ToDo", "description": "born closed", "status": "Closed"}).insert()
		self.addCleanup(lambda: frappe.db.delete("ToDo", {"description": "born closed"}))
		(created,) = self._take()
		self.assertTrue(evaluate_bool(parse_expression(BECAME_CLOSED), {"input": created}))

	def test_a_record_created_and_moved_at_once_starts_two_runs_each_with_its_own_save(self):
		"""WF-REMIND: an order booked and moved 22 ms later. Two saves, two runs; only the move "became Closed".

		A guard that re-reads the row sees the later save in both runs and passes twice: that is the reader's choice,
		``input`` is the snapshot of the save that started the run.
		"""
		self.entry["changed_fields"] = ["status"]
		doc = frappe.get_doc({"doctype": "ToDo", "description": f"born open {uuid.uuid4().hex[:6]}", "status": "Open"}).insert()
		self.addCleanup(frappe.delete_doc, "ToDo", doc.name, force=True)
		doc.status = "Closed"
		doc.save()
		created, moved = self._take()
		self.assertEqual((created["status"], created["_trigger"]["is_new"]), ("Open", True))
		self.assertEqual((moved["status"], moved["_trigger"]["previous"]["status"]), ("Closed", "Open"))
		check = parse_expression(BECAME_CLOSED)
		self.assertEqual([evaluate_bool(check, {"input": run}) for run in (created, moved)], [False, True])
		reread = {"status": frappe.db.get_value("ToDo", doc.name, "status")}  # what a later re-read in either run sees
		self.assertTrue(all(evaluate_bool(check, {"input": {**run, **reread}}) for run in (created, moved)))

	def test_changed_fields_on_the_trigger_skips_other_edits(self):
		self.entry["changed_fields"] = ["status"]
		doc = self._todo()
		self.assertEqual(len(self._take()), 1)  # creating it counts
		doc.description = doc.description + " x"
		doc.save()
		self.assertEqual(self._take(), [])  # no run at all
		doc.status = "Closed"
		doc.save()
		self.assertEqual([r["_trigger"]["changed"] for r in self._take()], [["status"]])

	def test_an_unreadable_field_is_never_reported(self):
		doc = self._todo()
		self._take()
		real = triggers._filter_payload_row

		def hide_status(row, doctype, owner, parenttype=None):
			out = real(row, doctype, owner, parenttype) if parenttype else real(row, doctype, owner)
			out.pop("status", None)
			return out

		with patch.object(triggers, "_filter_payload_row", side_effect=hide_status):
			doc.status = "Closed"
			doc.save()
		(run,) = self._take()
		self.assertEqual(run["_trigger"]["changed"], [])
		self.assertNotIn("status", run["_trigger"]["previous"])

	def test_other_events_are_unchanged(self):
		doc = self._todo()
		payload = triggers.build_doc_event_payload(doc, "Administrator", "after_insert")
		self.assertNotIn("previous", payload["_trigger"])
		self.assertNotIn("changed", payload["_trigger"])
