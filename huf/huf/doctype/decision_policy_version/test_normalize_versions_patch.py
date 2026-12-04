"""The version normalisation patch: pure time helpers and idempotent renumbering."""

from datetime import datetime

from frappe.tests import IntegrationTestCase

from huf.patches.v1 import normalize_decision_policy_versions as patch


class TestNormalizeVersionsPatch(IntegrationTestCase):
	def test_utc_row_is_detected_and_converted_in_a_non_utc_site_zone(self):
		created = datetime(2026, 12, 4, 22, 46, 0)  # site time, Asia/Kolkata
		utc_written = datetime(2026, 12, 4, 17, 16, 0)  # the same moment, in UTC
		self.assertTrue(patch.looks_like_utc(utc_written, created, "Asia/Kolkata"))
		self.assertEqual(patch.utc_to_site(utc_written, "Asia/Kolkata"), created)

	def test_site_time_row_is_left_alone(self):
		created = datetime(2026, 12, 4, 22, 46, 0)
		self.assertFalse(patch.looks_like_utc(datetime(2026, 12, 4, 22, 47, 0), created, "Asia/Kolkata"))

	def test_utc_site_zone_never_converts(self):
		created = datetime(2026, 12, 4, 22, 46, 0)
		self.assertFalse(patch.looks_like_utc(datetime(2026, 12, 4, 17, 16, 0), created, "UTC"))

	def test_execute_twice_changes_nothing_further(self):
		patch.execute()
		patch.execute()

	def test_legacy_v0_rows_are_renumbered_and_utc_times_shifted_once(self):
		import json
		from datetime import timedelta
		from unittest.mock import patch as mock_patch

		import frappe

		from huf.huf.doctype.decision_policy_version.test_decision_policy_version_numbering import DEFINITION

		frappe.set_user("Administrator")
		policy = frappe.get_doc(
			{"doctype": "Decision Policy", "policy_name": "z5-legacy", "purpose": "Generic", "definition_json": json.dumps(DEFINITION)}
		).insert(ignore_permissions=True)
		first = frappe.get_doc("Decision Policy Version", policy.publish_version())
		second = frappe.get_doc("Decision Policy Version", policy.publish_version())
		# Make them look like legacy rows: v0/v1, published_at written in UTC (site zone Asia/Kolkata).
		created = datetime(2026, 12, 4, 22, 46, 0)
		for doc, number in ((first, 0), (second, 1)):
			frappe.db.set_value(
				"Decision Policy Version",
				doc.name,
				{"version_number": number, "creation": created, "published_at": created - timedelta(hours=5, minutes=30)},
				update_modified=False,
			)
		try:
			with mock_patch.object(patch, "get_system_timezone", return_value="Asia/Kolkata"):
				patch.execute()
				patch.execute()
			rows = {
				r.name: r
				for r in frappe.get_all(
					"Decision Policy Version", {"policy": policy.name}, ["name", "version_number", "published_at"]
				)
			}
			self.assertEqual(rows[first.name].version_number, 1)
			self.assertEqual(rows[second.name].version_number, 2)
			for row in rows.values():
				self.assertEqual(row.published_at, created)
		finally:
			for name in (first.name, second.name):
				frappe.delete_doc("Decision Policy Version", name, ignore_permissions=True, force=True)
			frappe.delete_doc("Decision Policy", policy.name, ignore_permissions=True, force=True)
