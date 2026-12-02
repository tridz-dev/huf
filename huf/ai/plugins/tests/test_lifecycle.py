"""Integration tests for the HUF Plugin registry (T08-PR9). Needs a bench site.

bench --site SITE run-tests --app huf --module huf.ai.plugins.tests.test_lifecycle
"""

import json
import unittest
from unittest import mock

import frappe

from huf.ai.app_seeding import apps_loader
from huf.ai.plugins import lifecycle as lc

APP = "plg_test_app"
PID = "com.acme.plgtest"
TOOL = "plg_test_tool"


def manifest(**kw):
	m = {"manifest_version": 1, "id": PID, "type": "frappe_app", "name": "Plg", "version": "1.0.0"}
	m.update(kw)
	return m


class TestPluginLifecycle(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._conf = dict(frappe.conf)
		frappe.conf[lc.FLAG] = 1
		self.cleanup()
		frappe.get_doc(
			{"doctype": "Agent Tool Function", "tool_name": TOOL, "description": "t", "tool_type": "Miscellaneous",
			 "function_path": "frappe.ping", "source_app": APP}
		).insert(ignore_permissions=True)

	def tearDown(self):
		self.cleanup()
		frappe.conf.clear()
		frappe.conf.update(self._conf)
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def cleanup(self):
		for pid in frappe.get_all(lc.PLUGIN, filters={"plugin_id": ["like", "com.acme.plg%"]}, pluck="name"):
			frappe.delete_doc(lc.PLUGIN, pid, force=True, ignore_permissions=True)
		if frappe.db.exists("Agent Tool Function", TOOL):
			frappe.delete_doc("Agent Tool Function", TOOL, force=True, ignore_permissions=True)

	def test_install_records_items_and_audit(self):
		res = lc.install(manifest(), "app", APP)
		self.assertEqual(res["status"], "Installed")
		doc = frappe.get_doc(lc.PLUGIN, PID)
		self.assertIn(("Agent Tool Function", TOOL), [(i.item_doctype, i.item_name) for i in doc.items])
		self.assertTrue(frappe.db.exists("Comment", {"reference_doctype": lc.PLUGIN, "reference_name": PID}))

	def test_install_is_idempotent(self):
		lc.install(manifest(), "app", APP)
		lc.install(manifest(), "app", APP)
		self.assertEqual(frappe.db.count(lc.PLUGIN, {"plugin_id": PID}), 1)

	def test_flag_off_is_inert(self):
		frappe.conf[lc.FLAG] = 0
		self.assertEqual(lc.install(manifest(), "app", APP), {"skipped": "registry_disabled"})
		self.assertFalse(frappe.db.exists(lc.PLUGIN, PID))
		self.assertEqual(lc.sync_app_plugins(APP), {"skipped": "registry_disabled"})

	def test_compat_gate_refuses(self):
		with self.assertRaises(lc.PluginInstallError):
			lc.install(manifest(huf_compat=">=99.0.0"), "app", APP)
		self.assertFalse(frappe.db.exists(lc.PLUGIN, PID))

	def test_sync_records_error_row_on_compat_failure(self):
		m = manifest(huf_compat=">=99.0.0")
		with mock.patch.object(lc, "_app_manifest", return_value=(m, "x")):
			res = lc.sync_app_plugins(APP)
		self.assertEqual(len(res["errors"]), 1)
		self.assertEqual(frappe.db.get_value(lc.PLUGIN, PID, "status"), "Error")

	def test_missing_dependency_sets_error_status(self):
		res = lc.install(manifest(depends_on={"plugins": {"com.acme.plgmissing": ">=1.0.0"}}), "app", APP)
		self.assertEqual(res["status"], "Error")
		self.assertIn("plgmissing", frappe.db.get_value(lc.PLUGIN, PID, "status_message"))

	def test_enable_refused_for_error_status(self):
		lc.install(manifest(depends_on={"plugins": {"com.acme.plgmissing": ">=1.0.0"}}), "app", APP)
		with self.assertRaises(frappe.ValidationError):
			lc.enable(PID)
		self.assertEqual(frappe.db.get_value(lc.PLUGIN, PID, "status"), "Error")

	def test_dependency_satisfied(self):
		lc.install(manifest(id="com.acme.plgbase"), "app", APP)
		res = lc.install(manifest(depends_on={"plugins": {"com.acme.plgbase": ">=1.0.0"}}), "app", APP)
		self.assertEqual(res["status"], "Installed")

	def test_untrusted_risky_caps_pending_approval(self):
		m = manifest(type="skill", capabilities_required={"network_origins": ["https://x.example"]})
		res = lc.install(m, "upload", None)
		self.assertEqual(res["status"], "Pending Approval")
		with self.assertRaises(frappe.ValidationError):
			lc.enable(PID)
		self.assertEqual(lc.approve_capabilities(PID)["status"], "Installed")

	def test_uninstall_removes_unmodified_items(self):
		lc.install(manifest(), "app", APP)
		res = lc.uninstall(PID)
		self.assertEqual(res["orphaned"], [])
		self.assertFalse(frappe.db.exists("Agent Tool Function", TOOL))
		self.assertFalse(frappe.db.exists(lc.PLUGIN, PID))

	def test_uninstall_orphans_modified_items(self):
		lc.install(manifest(), "app", APP)
		frappe.db.set_value("Agent Tool Function", TOOL, "description", "edited by admin", update_modified=True)
		frappe.db.sql("update `tabAgent Tool Function` set modified = modified + interval 1 minute where name=%s", TOOL)
		res = lc.uninstall(PID)
		self.assertEqual(res["orphaned"], [f"Agent Tool Function:{TOOL}"])
		self.assertTrue(frappe.db.exists("Agent Tool Function", TOOL))
		self.assertEqual(frappe.db.get_value(lc.PLUGIN, PID, "status"), "Disabled")

	def test_disable_enable_roundtrip(self):
		lc.install(manifest(), "app", APP)
		self.assertEqual(lc.disable(PID)["status"], "Disabled")
		self.assertEqual(lc.enable(PID)["status"], "Installed")

	def test_whitelisted_api_requires_system_manager(self):
		lc.install(manifest(), "app", APP)
		user = "plg-test-user@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "Plg", "send_welcome_email": 0}).insert(
				ignore_permissions=True
			)
		frappe.set_user(user)
		for fn in (lc.uninstall_plugin, lc.disable_plugin, lc.enable_plugin, lc.approve_plugin_capabilities):
			with self.assertRaises(frappe.PermissionError):
				fn(PID)
		with self.assertRaises(frappe.PermissionError):
			lc.install_app_plugin(APP)
		frappe.set_user("Administrator")

	def test_on_app_uninstalled_hook(self):
		lc.install(manifest(), "app", APP)
		lc.on_app_uninstalled(APP)
		self.assertFalse(frappe.db.exists(lc.PLUGIN, PID))

	def test_backfill_patch_idempotent_and_flag_independent(self):
		from huf.patches.v1 import backfill_huf_plugin_rows as patch

		frappe.conf[lc.FLAG] = 0
		with mock.patch.object(lc, "_app_manifest", side_effect=lambda a: (manifest(), "x") if a == APP else None):
			lc.sync_app_plugins(APP, force=True)
			patch.execute()  # runs over real installed apps; must not fail
			lc.sync_app_plugins(APP, force=True)
		self.assertEqual(frappe.db.count(lc.PLUGIN, {"plugin_id": PID}), 1)

	def test_synthesised_manifest_for_seeded_app_dir(self):
		import os

		from huf.ai.app_seeding import tests as seed_tests

		m = lc.mf.synthesize_manifest(os.path.join(os.path.dirname(seed_tests.__file__), "fixture_app"))
		self.assertEqual(m["type"], "frappe_app")
		self.assertEqual(lc.check_manifest(m), [])


class TestRequiredHufVersion(unittest.TestCase):
	def setUp(self):
		self._conf = dict(frappe.conf)

	def tearDown(self):
		frappe.conf.clear()
		frappe.conf.update(self._conf)

	def test_flag_off_not_enforced(self):
		frappe.conf["huf_plugin_registry_enabled"] = 0
		self.assertIsNone(apps_loader.check_required_huf_version(">=99.0.0"))

	def test_enforced_when_on(self):
		frappe.conf["huf_plugin_registry_enabled"] = 1
		self.assertIn("requires HUF", apps_loader.check_required_huf_version(">=99.0.0"))
		self.assertIn("requires HUF", apps_loader.check_required_huf_version("99.0.0"))
		self.assertIsNone(apps_loader.check_required_huf_version(">=0.1.0"))
		self.assertIsNone(apps_loader.check_required_huf_version(""))
		self.assertIsNone(apps_loader.check_required_huf_version("garbage"))
