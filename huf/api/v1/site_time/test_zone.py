"""The site's time zone is readable, and a naive site-local datetime converts to UTC ISO (Q-29)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1.site_time import zone as site_time
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.site_time import handlers


class TestSiteTime(IntegrationTestCase):
	def test_a_naive_local_datetime_becomes_utc_iso(self):
		with patch.object(site_time, "get_system_timezone", return_value="Asia/Kolkata"):
			self.assertEqual(site_time.to_utc_iso("2026-12-27 10:30:00"), "2026-12-27T05:00:00Z")
			self.assertEqual(site_time.to_utc_iso("2026-12-27 10:30:00.250"), "2026-12-27T05:00:00.250000Z")
			self.assertIsNone(site_time.to_utc_iso(None))
		with patch.object(site_time, "get_system_timezone", return_value="America/New_York"):  # winter and summer offsets
			self.assertEqual(site_time.to_utc_iso("2026-01-15 12:00:00"), "2026-01-15T17:00:00Z")
			self.assertEqual(site_time.to_utc_iso("2026-07-15 12:00:00"), "2026-07-15T16:00:00Z")

	def test_an_unknown_zone_falls_back_to_utc(self):
		with patch.object(site_time, "get_system_timezone", return_value="Mars/Olympus"):
			self.assertEqual(site_time.to_utc_iso("2026-12-27 10:30:00"), "2026-12-27T10:30:00Z")

	def test_the_endpoint_answers_zone_offset_and_now_for_a_plain_user(self):
		email = f"tz-{frappe.generate_hash(length=6)}@example.com"
		frappe.get_doc({"doctype": "User", "email": email, "first_name": "Tz", "send_welcome_email": 0}).insert(ignore_permissions=True)
		self.addCleanup(frappe.db.rollback)
		frappe.set_user(email)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(site_time, "get_system_timezone", return_value="Asia/Kolkata"):
			out = handlers.handle_site_time(RequestContext(user=email, auth_mode=AuthMode.SESSION))
		self.assertEqual((out["time_zone"], out["utc_offset_minutes"]), ("Asia/Kolkata", 330))
		self.assertTrue(out["now"].endswith("Z"))
