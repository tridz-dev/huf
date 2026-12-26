# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Bench tests for the published-capability screens' read endpoints (T07-PR12).

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_ui_api
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import tool_confirmation as tc
from huf.ai.external import ui_api
from huf.ai.external.invoke import APPROVAL_TOOL_PREFIX

PREFIX = "t07pr12-"
ADMIN = "t07pr12-admin@example.com"
USER_A = "t07pr12-a@example.com"
USER_B = "t07pr12-b@example.com"


def _user(email, roles):
	if not frappe.db.exists("User", email):
		doc = frappe.get_doc({"doctype": "User", "email": email, "first_name": "t07", "send_welcome_email": 0})
		for role in roles:
			doc.append("roles", {"role": role})
		doc.insert(ignore_permissions=True)
	return email


def _row(user, key, state="pending", args=None):
	return frappe.get_doc(
		{
			"doctype": tc.DOCTYPE,
			"user": user,
			"tool": f"{APPROVAL_TOOL_PREFIX}{PREFIX}{key}",
			"state": state,
			"expires_at": frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=15),
			"args_hash": "h",
			"summary": "{}",
			"redacted_args": json.dumps({"capability": PREFIX + key, "arguments": args or {"q": 1}}),
			"raw_args": "{}",
		}
	).insert(ignore_permissions=True)


class TestCapabilityUiApi(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		_user(ADMIN, ["System Manager"])
		_user(USER_A, ["Huf User"])
		_user(USER_B, ["Huf User"])

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.delete(tc.DOCTYPE, {"tool": ("like", f"{APPROVAL_TOOL_PREFIX}{PREFIX}%")})
		frappe.db.commit()

	def _as(self, user, fn, *a, **kw):
		frappe.set_user(user)
		try:
			return fn(*a, **kw)
		finally:
			frappe.set_user("Administrator")

	def test_guest_is_refused(self):
		with self.assertRaises(frappe.AuthenticationError):
			self._as("Guest", ui_api.get_capability_publishing_status)
		with self.assertRaises(frappe.AuthenticationError):
			self._as("Guest", ui_api.list_capability_requests)

	def test_status_reflects_flag_and_role(self):
		with patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 0}):
			self.assertFalse(self._as(USER_A, ui_api.get_capability_publishing_status)["enabled"])
		with patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 1}):
			user = self._as(USER_A, ui_api.get_capability_publishing_status)
			admin = self._as(ADMIN, ui_api.get_capability_publishing_status)
		self.assertTrue(user["enabled"])
		self.assertFalse(user["can_manage"])
		self.assertFalse(user["can_view_all_requests"])
		self.assertTrue(admin["can_manage"])
		self.assertTrue(admin["can_view_all_requests"])

	def test_user_without_role_sees_only_own_requests(self):
		_row(USER_A, "one")
		_row(USER_B, "two")
		out = self._as(USER_A, ui_api.list_capability_requests)
		self.assertEqual(out["scope"], "own")
		self.assertEqual({r["capability"] for r in out["requests"]}, {PREFIX + "one"})

	def test_admin_sees_all_with_arguments(self):
		_row(USER_A, "one", args={"order": "42"})
		_row(USER_B, "two")
		out = self._as(ADMIN, ui_api.list_capability_requests, capability=PREFIX + "one")
		self.assertEqual(out["scope"], "all")
		self.assertEqual(len(out["requests"]), 1)
		self.assertEqual(out["requests"][0]["arguments"], {"order": "42"})
		self.assertEqual(out["requests"][0]["requested_by"], USER_A)

	def test_state_filter_and_validation(self):
		_row(USER_A, "one", state="approved")
		_row(USER_A, "two", state="pending")
		out = self._as(USER_A, ui_api.list_capability_requests, state="pending")
		self.assertEqual({r["capability"] for r in out["requests"]}, {PREFIX + "two"})
		with self.assertRaises(frappe.ValidationError):
			self._as(USER_A, ui_api.list_capability_requests, state="bogus")

	def test_expired_requests_are_not_waiting(self):
		doc = _row(USER_A, "one")
		past = frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-1)
		frappe.db.set_value(tc.DOCTYPE, doc.name, "expires_at", past)
		self.assertEqual(self._as(USER_A, ui_api.list_capability_requests, state="pending")["requests"], [])
		self.assertEqual(len(self._as(USER_A, ui_api.list_capability_requests)["requests"]), 1)

	def test_publishing_a_page_is_told_in_words(self):
		summary = {
			"action": "Publish page: About us", "preview_url": "/about?preview=1", "arguments_truncated": False,
			"arguments": ["Page: About us", "Data shown, records: where status = Open: now", "Preview: /about?preview=1"],
		}
		doc = _row(USER_A, "page")
		tool = f"{APPROVAL_TOOL_PREFIX}@pages.publish"
		frappe.db.set_value(tc.DOCTYPE, doc.name, {"tool": tool, "summary": json.dumps(summary)})
		self.addCleanup(frappe.db.delete, tc.DOCTYPE, {"name": doc.name})
		_row(USER_A, "one")
		out = self._as(USER_A, ui_api.list_capability_requests, state="pending")["requests"]
		cards = {r["capability"]: r["card"] for r in out}
		self.assertIsNone(cards[PREFIX + "one"])
		card = cards["@pages.publish"]
		self.assertEqual((card["title"], card["preview_url"]), (summary["action"], summary["preview_url"]))
		self.assertEqual(
			card["facts"],
			[
				{"label": "Page", "value": "About us"},
				{"label": "Data shown, records", "value": "where status = Open: now"},
			],
		)

	def test_other_tools_are_not_listed(self):
		doc = _row(USER_A, "one")
		frappe.db.set_value(tc.DOCTYPE, doc.name, "tool", "send_whatsapp")
		self.assertEqual(self._as(USER_A, ui_api.list_capability_requests)["requests"], [])
		frappe.db.set_value(tc.DOCTYPE, doc.name, "tool", f"{APPROVAL_TOOL_PREFIX}{PREFIX}one")
