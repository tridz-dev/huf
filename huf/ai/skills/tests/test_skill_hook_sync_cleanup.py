# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Orphan cleanup and scan cache of the ``huf_skills`` hook sync."""

import os
import shutil
import tempfile
import time
from pathlib import Path
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.skills import hooks

APP = "hook-sync-app"
OTHER_APP = "hook-sync-other-app"
PREFIX = "hook-sync-test"
SKILL = f"{PREFIX}-one"
OTHER_SKILL = f"{PREFIX}-two"
MANIFEST_PATH = f"{__name__}.manifest"


def manifest():
	return {"description": "Hook sync test skill", "instructions": "Do the thing."}


def declare(*names):
	return [{"skill_name": name, "function_path": MANIFEST_PATH} for name in names]


class FrappeWith:
	"""The ``frappe`` module with some functions replaced, for the module under test only."""

	def __init__(self, **replaced):
		self.__dict__.update(replaced)

	def __getattr__(self, name):
		return getattr(frappe, name)


class TestHookSkillCleanup(IntegrationTestCase):
	"""Two fake installed apps declare skills; the skills of the real apps are never touched."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.tmp = Path(tempfile.mkdtemp(prefix="huf_hook_sync_"))
		self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
		self.installed = [APP, OTHER_APP]
		self.declared = {APP: declare(SKILL), OTHER_APP: declare(OTHER_SKILL)}
		for app in self.installed:
			(self.tmp / app).mkdir()
			(self.tmp / app / "hooks.py").write_text("", encoding="utf-8")
			self.touch_hooks(app, time.time() - 7 * 86400)

		def get_hooks(hook=None, *args, **kwargs):
			if hook == "huf_skills":
				return self.declared.get(kwargs.get("app_name"), [])
			return frappe.get_hooks(hook, *args, **kwargs)

		def app_path(app, *joins):
			return str((self.tmp / app).joinpath(*joins)) if app in self.declared else frappe.get_app_path(app, *joins)

		def delete_doc(doctype, name, *args, **kwargs):
			# A full sync also sees the skills of the site's real apps: leave those alone.
			if doctype == "Skill" and not str(name).startswith(PREFIX):
				return None
			return frappe.delete_doc(doctype, name, *args, **kwargs)

		for patcher in (
			mock.patch.object(
				hooks,
				"frappe",
				FrappeWith(
					get_installed_apps=lambda: list(self.installed),
					get_hooks=get_hooks,
					get_app_path=app_path,
					delete_doc=delete_doc,
				),
			),
			mock.patch.object(hooks, "sync_app_skill_folders", return_value={"skipped": []}),
		):
			patcher.start()
			self.addCleanup(patcher.stop)
		self.addCleanup(self._clean_records)
		self._clean_records()

	def _clean_records(self):
		for name in frappe.get_all("Skill", filters={"skill_name": ["like", f"{PREFIX}%"]}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		frappe.db.delete("Deleted Document", {"deleted_name": ["like", f"{PREFIX}%"]})
		hooks._drop_cached_scans([APP])
		hooks._drop_cached_scans([OTHER_APP])
		frappe.db.commit()  # nosemgrep: the importer commits, so the cleanup must be committed too

	def touch_hooks(self, app, when):
		os.utime(self.tmp / app / "hooks.py", (when, when))

	def assert_kept(self, *names):
		for name in names:
			self.assertTrue(frappe.db.exists("Skill", name), f"{name} was deleted")
			self.assertFalse(self.deleted_document(name), f"{name} has a Deleted Document")

	def deleted_document(self, name):
		return frappe.db.exists("Deleted Document", {"deleted_doctype": "Skill", "deleted_name": name})

	# ---- migrate: full, cached sync ------------------------------------------

	def test_apps_skipped_by_the_cache_keep_their_hook_skills(self):
		self.assertEqual(hooks.sync_app_skills()["total_skills"], 2)
		again = hooks.sync_app_skills()
		self.assertEqual(again["total_skills"], 0)  # both apps came from the cache
		self.assert_kept(SKILL, OTHER_SKILL)

	def test_a_rescan_of_one_app_keeps_the_skills_of_the_cached_app(self):
		hooks.sync_app_skills()
		self.touch_hooks(APP, time.time() + 60)
		self.assertEqual(hooks.sync_app_skills()["synced_apps"], [APP])
		self.assert_kept(SKILL, OTHER_SKILL)

	def test_a_cached_app_keeps_a_skill_whose_manifest_name_differs_from_the_hook(self):
		self.declared = {
			APP: [{"skill_name": "declared-as", "function_path": MANIFEST_PATH}],
			OTHER_APP: [],
		}
		with mock.patch.object(hooks, "_call_skill_function", return_value={**manifest(), "name": SKILL}):
			hooks.sync_app_skills()
			hooks.sync_app_skills()
		self.assert_kept(SKILL)

	def test_a_declared_skill_whose_function_fails_is_kept(self):
		hooks.sync_app_skills()
		with mock.patch.object(hooks, "_call_skill_function", return_value=None):
			hooks.sync_app_skills(use_cache=False)
			hooks.sync_app_skills(APP)
		self.assert_kept(SKILL, OTHER_SKILL)

	# ---- install: sync of one app --------------------------------------------

	def test_install_keeps_the_skills_it_just_synced(self):
		self.assertEqual(hooks.sync_app_skills(APP)["total_skills"], 1)
		self.assert_kept(SKILL)

	def test_an_app_sync_removes_only_the_undeclared_skill_of_that_app(self):
		self.declared[APP] = declare(SKILL, f"{PREFIX}-gone")
		hooks.sync_app_skills()
		self.declared[APP] = declare(SKILL)
		hooks.sync_app_skills([APP])
		self.assertFalse(frappe.db.exists("Skill", f"{PREFIX}-gone"))
		self.assert_kept(SKILL, OTHER_SKILL)

	# ---- the source really went away -----------------------------------------

	def test_a_skill_dropped_from_the_hook_is_deleted(self):
		hooks.sync_app_skills()
		self.declared[APP] = []
		self.touch_hooks(APP, time.time() + 60)
		hooks.sync_app_skills()
		self.assertFalse(frappe.db.exists("Skill", SKILL))
		self.assertTrue(self.deleted_document(SKILL))
		self.assert_kept(OTHER_SKILL)

	def test_the_skills_of_an_uninstalled_app_are_deleted(self):
		hooks.sync_app_skills()
		self.installed.remove(APP)
		hooks.sync_app_skills()
		self.assertFalse(frappe.db.exists("Skill", SKILL))
		self.assert_kept(OTHER_SKILL)

	# ---- cache freshness -----------------------------------------------------

	def test_a_recent_hooks_edit_is_scanned_whatever_the_site_time_zone(self):
		for zone in ("Pacific/Kiritimati", "UTC", "Pacific/Pago_Pago"):
			with (
				self.subTest(zone=zone),
				mock.patch("frappe.utils.data.get_system_timezone", return_value=zone),
			):
				hooks._update_cached_scans([APP])
				self.touch_hooks(APP, time.time() - 60)
				self.assertNotIn(APP, hooks._get_apps_to_scan())
				self.touch_hooks(APP, time.time() + 60)
				self.assertIn(APP, hooks._get_apps_to_scan())

	def test_a_scan_time_without_a_time_zone_is_not_trusted(self):
		with mock.patch.object(hooks, "_get_cached_scans", return_value={APP: "2999-01-01T00:00:00"}):
			self.assertIn(APP, hooks._get_apps_to_scan())
