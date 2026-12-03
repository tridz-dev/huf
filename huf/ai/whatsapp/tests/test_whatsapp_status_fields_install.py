"""frappe_whatsapp installed after Huf (or Huf installed first) must still end with the status columns."""

import unittest
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf import hooks, install


class TestStatusFieldsInstallPaths(unittest.TestCase):
	def test_hooks_run_the_ensure_on_install_migrate_and_app_install(self):
		self.assertIn("huf.install.after_migrate", hooks.after_migrate)
		self.assertIn("huf.install.on_app_installed_ensure_whatsapp_fields", hooks.after_app_install)

	def test_after_app_install_creates_fields_when_frappe_whatsapp_arrives_later(self):
		with patch.object(install, "ensure_whatsapp_message_status_fields") as ensure:
			install.on_app_installed_ensure_whatsapp_fields("frappe_whatsapp")
			install.on_app_installed_ensure_whatsapp_fields("erpnext")
		ensure.assert_called_once_with()

	def test_after_install_also_runs_it_in_case_frappe_whatsapp_came_first(self):
		import inspect

		self.assertIn("ensure_whatsapp_message_status_fields()", inspect.getsource(install.after_install))

	def test_after_migrate_runs_it(self):
		import inspect

		self.assertIn("ensure_whatsapp_message_status_fields()", inspect.getsource(install.after_migrate))

	def test_ensure_is_idempotent_and_skips_present_fields(self):
		meta = MagicMock()
		meta.has_field.side_effect = lambda n: n in ("pricing_billable", "conversation_id")
		with (
			patch.object(install.frappe.db, "exists", return_value=True),
			patch.object(install.frappe, "get_meta", return_value=meta),
			patch("frappe.custom.doctype.custom_field.custom_field.create_custom_fields") as create,
		):
			install.ensure_whatsapp_message_status_fields()
		names = {f["fieldname"] for f in create.call_args.args[0]["WhatsApp Message"]}
		self.assertEqual(names, set(install.WHATSAPP_MESSAGE_STATUS_FIELDS) - {"pricing_billable", "conversation_id"})

	def test_ensure_is_a_noop_without_the_doctype(self):
		with (
			patch.object(install.frappe.db, "exists", return_value=False),
			patch("frappe.custom.doctype.custom_field.custom_field.create_custom_fields") as create,
		):
			install.ensure_whatsapp_message_status_fields()
		create.assert_not_called()


class TestStatusFieldsOnRealSite(IntegrationTestCase):
	def test_columns_exist_on_this_site(self):
		if not frappe.db.exists("DocType", "WhatsApp Message"):
			self.skipTest("frappe_whatsapp not installed")
		install.ensure_whatsapp_message_status_fields()
		for name in ("status_error_code", "status_meta", "pricing_billable"):
			self.assertTrue(frappe.get_meta("WhatsApp Message").has_field(name), name)
