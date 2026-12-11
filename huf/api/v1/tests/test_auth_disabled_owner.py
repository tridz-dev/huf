# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""An API key stops working when the user who owns it is disabled.

bench --site <site> run-tests --app huf --module huf.api.v1.tests.test_auth_disabled_owner
"""

from types import SimpleNamespace

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1 import auth
from huf.huf.doctype.huf_api_key.huf_api_key import create_api_key, verify_key
from huf.install import create_huf_roles

OWNER = "f4b-key-owner@example.com"


class TestApiKeyOfDisabledOwner(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		create_huf_roles()
		if not frappe.db.exists("User", OWNER):
			frappe.get_doc(
				{"doctype": "User", "email": OWNER, "first_name": "Key", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		frappe.db.set_value("User", OWNER, "enabled", 1)
		self.key = create_api_key(label="f4b disabled owner", scopes=["mcp:read"])
		frappe.db.set_value("Huf API Key", {"key_id": self.key["key_id"]}, "owner", OWNER)
		self.request = SimpleNamespace(headers={"X-Huf-Api-Key": self.key["raw_secret"]})

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.delete("Huf API Key", {"key_id": self.key["key_id"]})
		frappe.db.delete("User", {"name": OWNER})
		frappe.db.commit()

	def test_a_key_of_an_enabled_owner_resolves(self):
		self.assertIsNotNone(verify_key(self.key["raw_secret"]))
		context = auth._resolve_api_key(self.request)
		self.assertIsNotNone(context)
		self.assertEqual(context.user, OWNER)

	def test_a_key_of_a_disabled_owner_is_refused_by_the_lookup_and_the_resolver(self):
		frappe.db.set_value("User", OWNER, "enabled", 0)
		self.assertIsNone(verify_key(self.key["raw_secret"]))
		self.assertIsNone(auth._resolve_api_key(self.request))

	def test_a_refused_key_is_not_recorded_as_used(self):
		frappe.db.set_value("User", OWNER, "enabled", 0)
		verify_key(self.key["raw_secret"])
		self.assertFalse(frappe.db.get_value("Huf API Key", {"key_id": self.key["key_id"]}, "last_used_at"))

	def test_the_key_works_again_when_the_owner_is_enabled(self):
		frappe.db.set_value("User", OWNER, "enabled", 0)
		self.assertIsNone(verify_key(self.key["raw_secret"]))
		frappe.db.set_value("User", OWNER, "enabled", 1)
		self.assertIsNotNone(verify_key(self.key["raw_secret"]))
