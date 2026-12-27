"""One feed or stream request follows many gateways or bundles; a service key gets its own budget (Q-47)."""

import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.events import feed
from huf.ai.events.access import Viewer
from huf.ai.service_access.service_users import create_service_user, ensure_service_role
from huf.api.v1.errors import ValidationError


class TestEventsManySources(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.tag = uuid.uuid4().hex[:6]
		self.start = int(frappe.db.sql("select coalesce(max(name), 0) from `tabHuf Event`")[0][0] or 0)
		for gateway, bundle in (("ga", "b1"), ("gb", "b1"), ("gc", "b2")):
			frappe.get_doc({"doctype": "Huf Event", "event_type": "config.applied", "subject_kind": "Bundle",
				"subject_name": bundle, "gateway": f"{gateway}-{self.tag}", "bundle": f"{bundle}-{self.tag}",
				"occurred_at": frappe.utils.now_datetime()}).insert(ignore_permissions=True)

	def _gateways(self, **filters):
		items, _cursor, _more = feed.fetch(Viewer("Administrator"), self.start, **filters)
		return sorted(i["gateway"] for i in items)

	def test_comma_separated_gateways_and_bundles(self):
		t = self.tag
		self.assertEqual(self._gateways(gateway=f"ga-{t}, gc-{t}"), [f"ga-{t}", f"gc-{t}"])
		self.assertEqual(self._gateways(gateway=f"gb-{t}"), [f"gb-{t}"])
		self.assertEqual(self._gateways(bundle=f"b1-{t},b2-{t}", gateway=f"gb-{t},gc-{t}"), [f"gb-{t}", f"gc-{t}"])

	def test_too_many_sources_is_refused(self):
		with self.assertRaises(ValidationError):
			feed.parse_names(",".join(f"g{i}" for i in range(feed.MAX_SOURCES + 1)), "gateway")

	def test_service_key_gets_its_own_rate_limit(self):
		ensure_service_role()
		out = create_service_user(f"evsrc-{self.tag}", "Channel Builder Service", rate_limit_per_minute=900)
		self.addCleanup(frappe.delete_doc, "User", out["user"], force=True, ignore_permissions=True)
		rate = frappe.db.get_value("Huf API Key", {"key_id": out["api_key_id"]}, "rate_limit_per_minute")
		self.assertEqual(rate, 900)
		with self.assertRaises(frappe.ValidationError):
			create_service_user(f"evsrc2-{self.tag}", "Channel Builder Service", rate_limit_per_minute=10**6)
