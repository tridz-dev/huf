"""Publish preview of a draft copy compares against the original flow, not an empty flow.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_diff_baseline
"""

from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.builder import service
from huf.ai.flow.builder.helpers import diff_baseline
from huf.ai.tools.hub import flow_builder

SCHEDULE = {"kind": "schedule", "config": {"cron": "0 9 * * *", "time_zone": "Asia/Kolkata"}}
END = [{"op": "add_node", "type": "output", "id": "send_morning", "config": {"value": "hi"}}]


class TestDiffBaseline(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		for name in self._made:
			frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _copy(self, title):
		made = service.create_flow_draft(title, ops=END, trigger=SCHEDULE, confirm=True)
		self._made.append(made["flow_id"])
		frappe.db.set_value("Flow Definition", made["flow_id"], "status", "Active")
		copy = flow_builder.fork_flow_to_draft(flow_id=made["flow_id"])
		self._made.append(copy["flow_id"])
		return made["flow_id"], copy["flow_id"]

	def _preview(self, flow_id):
		return flow_builder.preview_flow_publish(flow_id=flow_id)

	def test_copy_with_one_changed_trigger_shows_only_that_change(self):
		original, copy = self._copy("Baseline daily")
		flow_builder.update_flow_draft(flow_id=copy, ops=[{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 8 * * *"}}], confirm=True)
		diff = self._preview(copy)["diff"]
		self.assertEqual((diff["summary"]["added"], diff["summary"]["removed"]), (0, 0))
		self.assertEqual((diff["summary"]["edges_added"], diff["summary"]["edges_removed"]), (0, 0))
		self.assertEqual(len(diff["changed"]), 1)
		cron = next(d for d in diff["changed"][0]["details"] if d["path"] == "config.cron")
		self.assertEqual((cron["before"], cron["after"]), ("0 9 * * *", "0 8 * * *"))
		self.assertEqual(diff["compared_against"]["flow_id"], original)
		self.assertIn("original flow 'Baseline daily' by name", self._preview(copy)["user_message"])

	def test_copy_with_an_added_step_shows_exactly_that_step(self):
		_, copy = self._copy("Baseline added")
		flow_builder.update_flow_draft(
			flow_id=copy, ops=[{"op": "add_node", "type": "output", "id": "extra", "config": {"value": "x"}, "after": "send_morning"}], confirm=True
		)
		diff = self._preview(copy)["diff"]
		self.assertEqual([n["id"] for n in diff["added"]], ["extra"])
		self.assertEqual(diff["removed"], [])

	def test_renamed_copy_keeps_its_baseline_through_the_recorded_link(self):
		original, copy = self._copy("Baseline renamed")
		frappe.db.set_value("Flow Definition", copy, "flow_name", "Evening digest")
		self.assertEqual(diff_baseline.linked_original(copy), original)
		diff = self._preview(copy)["diff"]
		self.assertTrue(diff["identical"], diff)
		self.assertEqual(diff["compared_against"]["flow_id"], original)

	def test_plain_new_flow_still_lists_everything_as_added(self):
		made = service.create_flow_draft("Baseline plain", ops=END, trigger=SCHEDULE, confirm=True)
		self._made.append(made["flow_id"])
		res = self._preview(made["flow_id"])
		self.assertNotIn("compared_against", res["diff"])
		self.assertGreaterEqual(res["diff"]["summary"]["added"], 2)
		self.assertNotIn("original flow", res["user_message"] or "")

	def test_unreadable_original_falls_back_without_leaking_it(self):
		original, copy = self._copy("Baseline secret original")
		with mock.patch.object(diff_baseline, "_readable", return_value=False):
			res = self._preview(copy)
		self.assertNotIn("compared_against", res["diff"])
		self.assertGreaterEqual(res["diff"]["summary"]["added"], 2)
		self.assertIn(diff_baseline.UNREADABLE_NOTE, res["user_message"])
		self.assertNotIn("0 9 * * *", repr(res["diff"]))

	def test_layout_only_change_is_labelled(self):
		_, copy = self._copy("Baseline layout")
		flow_builder.update_flow_draft(flow_id=copy, ops=[{"op": "move", "node_id": "send_morning", "x": 5, "y": 6}], confirm=True)
		changed = self._preview(copy)["diff"]["changed"]
		self.assertEqual([c["id"] for c in changed], ["send_morning"])
		self.assertTrue(changed[0]["layout_only"])
