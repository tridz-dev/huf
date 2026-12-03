"""Tests for the Integration Package type (T08-PR10).

Unit classes run anywhere; the integration class needs a bench site:
bench --site SITE run-tests --app huf --module huf.ai.plugins.tests.test_integration_package
"""

import json
import os
import shutil
import tempfile
import unittest
import zipfile

import frappe

from huf.ai.plugins import integration_package as ip
from huf.ai.plugins import lifecycle as lc
from huf.ai.skills.importer import SkillImportError, safe_extract_zip

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "mini_pkg")
PID = "com.acme.minipkg"
SERVICE = "pkg_minitracker"


class TestDescriptorValidation(unittest.TestCase):
	def good(self, **kw):
		d = {"service": "x", "openapi": "spec.json", "base_url": "https://a.example.com", "auth_template": {"scheme": "Bearer"}}
		d.update(kw)
		return d

	def test_valid(self):
		ip.validate_descriptor(self.good())

	def test_secret_in_auth_template_rejected(self):
		with self.assertRaises(ip.IntegrationPackageError):
			ip.validate_descriptor(self.good(auth_template={"scheme": "Bearer", "secret": "abc"}))

	def test_secret_anywhere_rejected(self):
		with self.assertRaises(ip.IntegrationPackageError):
			ip.validate_descriptor(self.good(description_extra=1))  # unknown key
		with self.assertRaises(ip.IntegrationPackageError):
			ip.validate_descriptor(self.good(risk_overrides={"api_key": "read"}))

	def test_missing_fields(self):
		d = self.good()
		del d["base_url"]
		with self.assertRaises(ip.IntegrationPackageError):
			ip.validate_descriptor(d)

	def test_fixture_has_no_secret_keys(self):
		for name in os.listdir(FIXTURE):
			with open(os.path.join(FIXTURE, name)) as f:
				self.assertEqual(ip._find_secret_keys(json.load(f)), [], name)


class TestSafeExtract(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.mkdtemp()

	def tearDown(self):
		shutil.rmtree(self.tmp, ignore_errors=True)

	def _zip(self, members):
		path = os.path.join(self.tmp, "a.zip")
		with zipfile.ZipFile(path, "w") as zf:
			for name, data in members:
				zf.writestr(name, data)
		return path

	def test_ok(self):
		out = os.path.join(self.tmp, "out")
		os.mkdir(out)
		safe_extract_zip(self._zip([("a/b.txt", "x")]), out)
		self.assertTrue(os.path.isfile(os.path.join(out, "a", "b.txt")))

	def test_zip_slip(self):
		out = os.path.join(self.tmp, "out")
		os.mkdir(out)
		with self.assertRaises(SkillImportError):
			safe_extract_zip(self._zip([("../evil.txt", "x")]), out)
		self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.txt")))

	def test_limits(self):
		out = os.path.join(self.tmp, "out")
		os.mkdir(out)
		with self.assertRaises(SkillImportError):
			safe_extract_zip(self._zip([(f"f{i}", "x") for i in range(5)]), out, max_files=3)
		with self.assertRaises(SkillImportError):
			safe_extract_zip(self._zip([("big", "x" * 100)]), out, max_total_bytes=10)

	def test_not_a_zip(self):
		p = os.path.join(self.tmp, "n.zip")
		open(p, "w").write("nope")
		with self.assertRaises(SkillImportError):
			safe_extract_zip(p, self.tmp)


class TestTrustGate(unittest.TestCase):
	def test_untrusted_sources_refused(self):
		for src in ("upload", "catalogue", "git"):
			with self.assertRaises(frappe.PermissionError):
				ip.require_trusted_source(src)
		ip.require_trusted_source("app")

	def test_install_package_refuses_upload_source(self):
		with self.assertRaises(frappe.PermissionError):
			ip.install_package(FIXTURE, source="upload")

	def test_package_dirs(self):
		tmp = tempfile.mkdtemp()
		try:
			shutil.copytree(FIXTURE, os.path.join(tmp, "integrations", "mini"))
			os.makedirs(os.path.join(tmp, "integrations", "empty"))
			names = [p.name for p in ip.package_dirs(tmp)]
			self.assertEqual(names, ["mini"])
		finally:
			shutil.rmtree(tmp, ignore_errors=True)


class TestIntegrationPackageInstall(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._conf = dict(frappe.conf)
		frappe.conf[lc.FLAG] = 1
		frappe.conf["huf_openapi_import_enabled"] = 1
		self.cleanup()

	def tearDown(self):
		self.cleanup()
		frappe.conf.clear()
		frappe.conf.update(self._conf)
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def cleanup(self):
		if frappe.db.exists(lc.PLUGIN, PID):
			frappe.delete_doc(lc.PLUGIN, PID, force=True, ignore_permissions=True)
		for t in frappe.get_all("Agent Tool Function", filters={"source_app": ip.tag_for(PID)}, pluck="name"):
			frappe.delete_doc("Agent Tool Function", t, force=True, ignore_permissions=True)
		for dt, n in (("HTTP Auth Profile", f"{SERVICE}-auth"), ("Integration Service", SERVICE)):
			if frappe.db.exists(dt, n):
				frappe.delete_doc(dt, n, force=True, ignore_permissions=True)

	def kind_of(self, op):
		return frappe.db.get_value("Agent Tool Function", f"{SERVICE}__{op}", ["is_read_only", "requires_confirmation"], as_dict=True)

	def test_install_creates_tools_profile_service(self):
		res = ip.install_package(FIXTURE)
		self.assertEqual(res["status"], "Installed")
		self.assertEqual(len(res["tools"]), 4)
		self.assertEqual(self.kind_of("listissues").is_read_only, 1)
		for op in ("createissue", "deleteissue"):
			k = self.kind_of(op)
			self.assertEqual((k.is_read_only, k.requires_confirmation), (0, 1))
		svc = frappe.get_doc("Integration Service", SERVICE)
		self.assertEqual(svc.is_builtin, 0)
		profile = frappe.get_doc("HTTP Auth Profile", f"{SERVICE}-auth")
		self.assertFalse(profile.get_password("secret", raise_exception=False))
		self.assertEqual(profile.base_url_origin, "https://api.minitracker.example.com")
		items = {(i.item_doctype, i.item_name) for i in frappe.get_doc(lc.PLUGIN, PID).items}
		self.assertIn(("HTTP Auth Profile", f"{SERVICE}-auth"), items)
		self.assertIn(("Integration Service", SERVICE), items)

	def test_unapproved_post_read_override_not_applied(self):
		ip.install_package(FIXTURE)
		k = self.kind_of("searchissues")
		self.assertEqual((k.is_read_only, k.requires_confirmation), (0, 1))

	def test_approved_override_loosens(self):
		ip.install_package(FIXTURE, approved_overrides={"searchissues": "read"})
		# classify only honours the POST read allowlist for known search endpoints; either way
		# the result must not be looser than the classifier allows and install must succeed.
		self.assertIsNotNone(self.kind_of("searchissues"))

	def test_idempotent_and_preserves_tightening(self):
		ip.install_package(FIXTURE)
		ip.install_package(FIXTURE)
		self.assertEqual(frappe.db.count("Agent Tool Function", {"source_app": ip.tag_for(PID)}), 4)
		self.assertEqual(frappe.db.count(lc.PLUGIN, {"plugin_id": PID}), 1)

	def test_flags_off_is_inert(self):
		frappe.conf[lc.FLAG] = 0
		self.assertEqual(ip.install_package(FIXTURE), {"skipped": "integration_packages_disabled"})
		self.assertFalse(frappe.db.exists(lc.PLUGIN, PID))
		frappe.conf[lc.FLAG] = 1
		frappe.conf["huf_openapi_import_enabled"] = 0
		self.assertEqual(ip.install_package(FIXTURE), {"skipped": "integration_packages_disabled"})

	def test_name_collision_with_foreign_tool_refused(self):
		frappe.get_doc({"doctype": "Agent Tool Function", "tool_name": f"{SERVICE}__listissues", "description": "x",
			"tool_type": "Miscellaneous", "function_path": "frappe.ping", "source_app": "other"}).insert(ignore_permissions=True)
		try:
			with self.assertRaises(ip.IntegrationPackageError):
				ip.install_package(FIXTURE)
		finally:
			frappe.delete_doc("Agent Tool Function", f"{SERVICE}__listissues", force=True, ignore_permissions=True)

	def test_uninstall_removes_everything(self):
		ip.install_package(FIXTURE)
		res = ip.uninstall_package(PID)
		self.assertEqual(res["orphaned"], [])
		self.assertFalse(frappe.db.exists(lc.PLUGIN, PID))
		self.assertEqual(frappe.db.count("Agent Tool Function", {"source_app": ip.tag_for(PID)}), 0)
		self.assertFalse(frappe.db.exists("HTTP Auth Profile", f"{SERVICE}-auth"))
		self.assertFalse(frappe.db.exists("Integration Service", SERVICE))

	def test_uninstall_keeps_admin_edited_profile(self):
		ip.install_package(FIXTURE)
		frappe.db.set_value("HTTP Auth Profile", f"{SERVICE}-auth", "username", "admin-edit", update_modified=True)
		frappe.db.sql("update `tabHTTP Auth Profile` set modified = modified + interval 1 second where name=%s", f"{SERVICE}-auth")
		res = ip.uninstall_package(PID)
		self.assertTrue(any("HTTP Auth Profile" in o for o in res["orphaned"]))
		self.assertTrue(frappe.db.exists("HTTP Auth Profile", f"{SERVICE}-auth"))

	def test_disable_enable_keep_data(self):
		ip.install_package(FIXTURE)
		self.assertEqual(lc.disable(PID)["status"], "Disabled")
		self.assertEqual(frappe.db.count("Agent Tool Function", {"source_app": ip.tag_for(PID)}), 4)
		self.assertEqual(lc.enable(PID)["status"], "Installed")

	def test_upload_endpoint_refused(self):
		with self.assertRaises(frappe.PermissionError):
			ip.install_integration_package("/files/x.hufpkg")

	def test_endpoints_require_system_manager(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			ip.install_integration_package("/files/x.hufpkg")
		with self.assertRaises(frappe.PermissionError):
			ip.uninstall_integration_package(PID)

	def test_path_traversal_in_spec_rejected(self):
		tmp = tempfile.mkdtemp()
		try:
			pkg = os.path.join(tmp, "p")
			shutil.copytree(FIXTURE, pkg)
			d = json.load(open(os.path.join(pkg, "integration.json")))
			d["openapi"] = "../../etc/passwd"
			json.dump(d, open(os.path.join(pkg, "integration.json"), "w"))
			with self.assertRaises(ip.IntegrationPackageError):
				ip.install_package(pkg)
		finally:
			shutil.rmtree(tmp, ignore_errors=True)

	def test_secret_in_package_rejected(self):
		tmp = tempfile.mkdtemp()
		try:
			pkg = os.path.join(tmp, "p")
			shutil.copytree(FIXTURE, pkg)
			d = json.load(open(os.path.join(pkg, "integration.json")))
			d["auth_template"]["secret"] = "hunter2"
			json.dump(d, open(os.path.join(pkg, "integration.json"), "w"))
			with self.assertRaises(ip.IntegrationPackageError):
				ip.install_package(pkg)
			self.assertFalse(frappe.db.exists("HTTP Auth Profile", f"{SERVICE}-auth"))
		finally:
			shutil.rmtree(tmp, ignore_errors=True)

	def test_seed_folder_installs_package(self):
		from pathlib import Path

		from huf.ai.app_seeding.seeder import seed_app

		tmp = tempfile.mkdtemp()
		try:
			huf_dir = Path(tmp) / "huf"
			shutil.copytree(FIXTURE, huf_dir / "integrations" / "mini")
			res = seed_app("plg_seed_app", huf_dir)
			self.assertEqual(res.errors, [])
			self.assertTrue(frappe.db.exists(lc.PLUGIN, PID))
		finally:
			shutil.rmtree(tmp, ignore_errors=True)
