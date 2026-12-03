"""Live-bench integration tests for the HTTP Auth Profile doctype.

Covers validation, shared use by two tools, secret rotation, role gating and
the fact that a non-System-Manager session cannot read the profile. Needs a
bench site with the Huf app installed:

bench --site <site> run-tests --app huf --module huf.ai.tests.test_http_auth_profile_integration
"""

import frappe
from frappe.tests import IntegrationTestCase

from huf.huf.doctype.http_auth_profile.auth_resolver import build_profile_auth, resolve_profile_auth

PROFILE = "DG T08 PR3 Test Profile"
TOOL_TYPE = "DG T08 PR3 Tool Type"


class TestHTTPAuthProfileIntegration(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def _ensure_tool_type(self):
		if not frappe.db.exists("Agent Tool Type", TOOL_TYPE):
			frappe.get_doc({"doctype": "Agent Tool Type", "name1": TOOL_TYPE}).insert(ignore_permissions=True)

	def _cleanup(self):
		for tool in frappe.get_all(
			"Agent Tool Function", filters={"tool_name": ["like", "dg_t08_pr3_%"]}, pluck="name"
		):
			frappe.delete_doc("Agent Tool Function", tool, force=True, ignore_permissions=True)
		if frappe.db.exists("HTTP Auth Profile", PROFILE):
			frappe.delete_doc("HTTP Auth Profile", PROFILE, force=True, ignore_permissions=True)
		if frappe.db.exists("Agent Tool Type", TOOL_TYPE):
			frappe.delete_doc("Agent Tool Type", TOOL_TYPE, force=True, ignore_permissions=True)

	def _profile(self, **overrides):
		data = {
			"doctype": "HTTP Auth Profile",
			"profile_name": PROFILE,
			"scheme": "Bearer",
			"base_url_origin": "https://api.example.com",
			"secret": "tok-initial",
		}
		data.update(overrides)
		return frappe.get_doc(data).insert(ignore_permissions=True)

	def test_origin_with_path_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._profile(base_url_origin="https://api.example.com/v1")

	def test_origin_is_normalised(self):
		doc = self._profile(base_url_origin="https://API.example.com/")
		self.assertEqual(doc.base_url_origin, "https://api.example.com")

	def test_api_key_header_requires_header_name(self):
		with self.assertRaises(frappe.ValidationError):
			self._profile(scheme="API Key Header", header_name="")

	def test_basic_requires_username(self):
		with self.assertRaises(frappe.ValidationError):
			self._profile(scheme="Basic", username="")

	def test_secret_is_required_for_secret_schemes(self):
		with self.assertRaises(frappe.ValidationError):
			self._profile(secret="")

	def test_crlf_in_extra_header_value_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._profile(extra_headers=[{"key": "X-A", "value": "a\r\nInjected: 1"}])

	def test_two_tools_share_one_profile_and_rotation_applies_to_both(self):
		self._ensure_tool_type()
		self._profile()
		for name in ("dg_t08_pr3_one", "dg_t08_pr3_two"):
			frappe.get_doc(
				{
					"doctype": "Agent Tool Function",
					"tool_name": name,
					"types": "GET",
					"description": "test",
					"base_url": "https://api.example.com/",
					"tool_type": TOOL_TYPE,
					"auth_profile": PROFILE,
				}
			).insert(ignore_permissions=True)
		for name in ("dg_t08_pr3_one", "dg_t08_pr3_two"):
			tool = frappe.get_doc("Agent Tool Function", name)
			self.assertEqual(tool.auth_profile, PROFILE)
			self.assertEqual(
				build_profile_auth(frappe.get_doc("HTTP Auth Profile", PROFILE)).headers["Authorization"],
				"Bearer tok-initial",
			)

		profile = frappe.get_doc("HTTP Auth Profile", PROFILE)
		profile.secret = "tok-rotated"  # noqa: S105
		profile.save(ignore_permissions=True)
		rotated = build_profile_auth(frappe.get_doc("HTTP Auth Profile", PROFILE))
		self.assertEqual(rotated.headers["Authorization"], "Bearer tok-rotated")

	def test_allowed_roles_gate_resolution(self):
		self._profile(allowed_roles=[{"role": "Huf User"}])
		user = "dg_t08_pr3_user@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "DG",
					"send_welcome_email": 0,
					"roles": [{"role": "Huf User"}],
				}
			).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("User", user, force=True, ignore_permissions=True))
		self.assertTrue(resolve_profile_auth(PROFILE, user).headers["Authorization"])

		other = "dg_t08_pr3_other@example.com"
		if not frappe.db.exists("User", other):
			frappe.get_doc(
				{"doctype": "User", "email": other, "first_name": "DG", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("User", other, force=True, ignore_permissions=True))
		with self.assertRaises(frappe.PermissionError):
			resolve_profile_auth(PROFILE, other)

	def test_non_admin_cannot_read_profile_or_secret(self):
		self._profile()
		user = "dg_t08_pr3_reader@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "DG",
					"send_welcome_email": 0,
					"roles": [{"role": "Huf User"}],
				}
			).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("User", user, force=True, ignore_permissions=True))
		frappe.set_user(user)
		self.assertFalse(frappe.has_permission("HTTP Auth Profile", "read", user=user))
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("HTTP Auth Profile", PROFILE).check_permission("read")
