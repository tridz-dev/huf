"""First published version is v1 and published_at is in the site time zone, whatever the OS zone is.

Run with:
    bench --site <site> run-tests --app huf --module huf.huf.doctype.decision_policy_version.test_decision_policy_version_numbering
"""

import json
import os
import time

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_datetime, now_datetime

DEFINITION = {
	"policy_id": "y4_numbering",
	"version": "1.0",
	"questions": [
		{
			"id": "route",
			"kind": "select",
			"instructions": "Choose a route",
			"options": [{"id": "billing", "description": "Billing"}, {"id": "shipping", "description": "Shipping"}],
		}
	],
	"minimum_confidence": 0.8,
	"fallback_action": "fallback",
	"store_state": False,
}


class TestDecisionPolicyVersionNumbering(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._tz = os.environ.get("TZ")
		policy = frappe.get_doc(
			{
				"doctype": "Decision Policy",
				"policy_name": "y4-numbering",
				"purpose": "Generic",
				"definition_json": json.dumps(DEFINITION),
			}
		).insert(ignore_permissions=True)
		self.policy = policy

	def tearDown(self):
		if self._tz is None:
			os.environ.pop("TZ", None)
		else:
			os.environ["TZ"] = self._tz
		time.tzset()
		for row in frappe.get_all("Decision Policy Version", {"policy": self.policy.name}, pluck="name"):
			frappe.delete_doc("Decision Policy Version", row, ignore_permissions=True, force=True)
		frappe.delete_doc("Decision Policy", self.policy.name, ignore_permissions=True, force=True)

	def test_numbering_starts_at_one_and_increments(self):
		first = frappe.get_doc("Decision Policy Version", self.policy.publish_version())
		second = frappe.get_doc("Decision Policy Version", self.policy.publish_version())
		self.assertEqual((first.version_number, second.version_number), (1, 2))
		self.assertTrue(first.name.endswith("_v1"))

	def test_published_at_is_site_time_even_with_a_non_utc_os_zone(self):
		os.environ["TZ"] = "Pacific/Auckland"
		time.tzset()
		version = frappe.get_doc("Decision Policy Version", self.policy.publish_version())
		drift = abs((get_datetime(version.published_at) - now_datetime()).total_seconds())
		self.assertLess(drift, 120, "published_at must be in the site time zone, not the OS zone")
