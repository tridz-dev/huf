# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Review fixes for the folder scan: cache key, hook takeover, disabled skills, limits."""

import json
import os
import shutil
from unittest import mock

import frappe

from huf.ai.skills import hooks
from huf.ai.skills.app_folders import fsread, scan
from huf.ai.skills.app_folders.guard import is_file_backed
from huf.ai.skills.tests.test_app_skill_folders import APP, OTHER_APP, PREFIX, FolderCase, write_skill

CATEGORY = "L4A Review Category"


class TestCacheKey(FolderCase):
	def test_an_app_that_drops_its_hook_gets_the_folder_skill(self):
		write_skill(self.skills, f"{PREFIX}-hooked")
		hooked = {f"{PREFIX}-hooked"}
		first = self.sync(use_cache=True, hook_names=hooked)
		self.assertEqual((first["created"], first["skipped"]), (0, []))
		self.assertEqual([item["skill"] for item in first["hook_wins"]], [f"{PREFIX}-hooked"])
		self.assertIsNone(self.skill(f"{PREFIX}-hooked"))
		# Same tree, hook gone: the cached "fully scanned" answer must not be reused.
		second = self.sync(use_cache=True, hook_names=set())
		self.assertEqual(second["created"], 1)
		self.assertIsNotNone(self.skill(f"{PREFIX}-hooked"))

	def test_the_cache_still_hits_when_nothing_changed(self):
		write_skill(self.skills, f"{PREFIX}-quiet")
		hooked = {f"{PREFIX}-other"}
		self.assertEqual(self.sync(use_cache=True, hook_names=hooked)["created"], 1)
		quiet = self.sync(use_cache=True, hook_names=hooked)
		self.assertEqual((quiet["created"], quiet["updated"], quiet["unchanged"]), (0, 0, 0))

	def test_a_new_hook_declaration_rescans_the_app(self):
		write_skill(self.skills, f"{PREFIX}-late")
		self.sync(use_cache=True, hook_names=set())
		again = self.sync(use_cache=True, hook_names={f"{PREFIX}-elsewhere"})
		self.assertEqual(again["unchanged"], 1)  # looked at again, not served from the cache

	def test_a_folder_record_deleted_by_hand_stays_deleted(self):
		write_skill(self.skills, f"{PREFIX}-deleted")
		write_skill(self.skills, f"{PREFIX}-kept")
		self.sync(use_cache=True)
		frappe.delete_doc("Skill", self.skill(f"{PREFIX}-deleted").name, force=True, ignore_permissions=True)
		again = self.sync(use_cache=True)  # what the next migrate does
		self.assertEqual((again["created"], again["skipped"]), (0, []))
		self.assertEqual(again["deleted_kept"], [{"app": APP, "skill": f"{PREFIX}-deleted"}])
		self.assertIsNone(self.skill(f"{PREFIX}-deleted"))
		self.assertEqual(self.skill(f"{PREFIX}-kept").status, "Active")
		self.sync(use_cache=False)
		self.assertIsNone(self.skill(f"{PREFIX}-deleted"))
		# and the scan is cached again, so it is not redone on every migrate
		self.assertIsNotNone(self.cache_value())

	def test_a_tree_too_big_to_fingerprint_is_never_cached(self):
		write_skill(self.skills, f"{PREFIX}-big-a")
		write_skill(self.skills, f"{PREFIX}-big-b")
		with mock.patch.object(fsread, "MAX_FINGERPRINT_ENTRIES", 1):
			self.assertEqual(self.sync(use_cache=True)["created"], 2)
			again = self.sync(use_cache=True)
		self.assertEqual(again["unchanged"], 2)  # scanned again: the digest could not cover every entry
		self.assertIsNone(self.cache_value())

	def cache_value(self):
		return scan._read_cache().get(f"{scan.CACHE_PREFIX}{APP}")

	def test_the_hook_win_is_logged(self):
		write_skill(self.skills, f"{PREFIX}-logged")
		with mock.patch.object(scan, "_logger") as logger:
			self.sync(hook_names={f"{PREFIX}-logged"})
		self.assertTrue(
			any(f"{PREFIX}-logged" in str(call) for call in logger.return_value.info.call_args_list)
		)


class TestDisabledSkillsReturn(FolderCase):
	def test_a_skill_whose_folder_returns_is_active_again(self):
		directory = write_skill(self.skills, f"{PREFIX}-back")
		self.sync()
		moved = self.tmp / "moved"
		shutil.move(str(directory), str(moved))
		self.assertEqual(self.sync()["disabled"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-back").status, "Disabled")
		shutil.move(str(moved), str(directory))
		self.assertEqual(self.sync()["updated"], 1)
		doc = self.skill(f"{PREFIX}-back")
		self.assertEqual((doc.status, doc.disabled_by_folder_scan), ("Active", 0))

	def test_an_administrators_disabled_stays_disabled(self):
		write_skill(self.skills, f"{PREFIX}-admin")
		self.sync()
		doc = self.skill(f"{PREFIX}-admin")
		doc.status = "Disabled"
		doc.save(ignore_permissions=True)
		self.assertEqual(self.sync()["unchanged"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-admin").status, "Disabled")

	def test_enabling_a_scan_disabled_skill_by_hand_clears_the_mark(self):
		directory = write_skill(self.skills, f"{PREFIX}-manual")
		self.sync()
		moved = self.tmp / "moved-manual"
		shutil.move(str(directory), str(moved))
		self.sync()
		doc = self.skill(f"{PREFIX}-manual")
		self.assertTrue(doc.disabled_by_folder_scan)
		doc.status = "Active"
		doc.save(ignore_permissions=True)
		self.assertEqual(self.skill(f"{PREFIX}-manual").disabled_by_folder_scan, 0)

	def test_a_client_cannot_set_the_mark(self):
		write_skill(self.skills, f"{PREFIX}-mark")
		self.sync()
		doc = self.skill(f"{PREFIX}-mark")
		doc.status = "Disabled"
		doc.disabled_by_folder_scan = 1
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual(doc.disabled_by_folder_scan, 0)


class TestHookTakeover(FolderCase):
	def _imported(self, name):
		write_skill(self.skills, name)
		self.sync()
		return self.skill(name).name

	def test_only_the_app_that_ships_the_folder_takes_the_record_over(self):
		name = self._imported(f"{PREFIX}-owned")
		with mock.patch.object(scan, "_logger") as logger:
			self.assertIsNone(scan.release_to_hook(name, OTHER_APP))
		self.assertTrue(is_file_backed(self.skill(f"{PREFIX}-owned")))
		self.assertTrue(logger.return_value.info.called)
		self.assertEqual(scan.release_to_hook(name, APP), f"skills/{PREFIX}-owned")
		self.assertFalse(is_file_backed(self.skill(f"{PREFIX}-owned")))

	def test_a_release_can_be_undone(self):
		name = self._imported(f"{PREFIX}-undo")
		cleared = scan.release_to_hook(name, APP)
		scan.restore_folder_source(name, cleared)
		self.assertTrue(is_file_backed(self.skill(f"{PREFIX}-undo")))

	def test_a_failing_hook_leaves_the_folder_record_in_place(self):
		name = self._imported(f"{PREFIX}-fails")
		manifest = {"name": f"{PREFIX}-fails", "title": "t", "description": "d"}
		with (
			mock.patch.object(
				hooks,
				"get_skills_by_app",
				return_value={APP: [{"skill_name": f"{PREFIX}-fails", "function_path": "x.y"}]},
			),
			mock.patch.object(hooks, "_call_skill_function", return_value=manifest),
			mock.patch.object(hooks, "_create_or_update_skill", side_effect=RuntimeError("boom")),
			mock.patch.object(hooks, "_declared_hook_names", return_value=set()),
			mock.patch.object(hooks, "sync_app_skill_folders", return_value={"skipped": []}),
		):
			result = hooks.sync_app_skills(apps_to_scan=None, use_cache=False)
		self.assertTrue(any("boom" in error for error in result["errors"]))
		doc = self.skill(f"{PREFIX}-fails")
		self.assertIsNotNone(doc, "the orphan cleanup must not delete it")
		self.assertTrue(is_file_backed(doc))
		self.assertEqual(doc.name, name)


class TestUpsertDetails(FolderCase):
	def test_text_frappe_sanitises_does_not_make_every_scan_an_update(self):
		write_skill(self.skills, f"{PREFIX}-angle", frontmatter={"metadata": {"author": "A <b> C"}})
		self.assertEqual(self.sync()["created"], 1)
		again = self.sync()
		self.assertEqual((again["updated"], again["unchanged"]), (0, 1))

	def test_a_refused_skill_creates_no_category(self):
		frappe.get_doc(
			{"doctype": "Skill", "skill_name": f"{PREFIX}-local", "title": "l", "description": "d"}
		).insert(ignore_permissions=True)
		write_skill(self.skills, f"{PREFIX}-local", frontmatter={"metadata": {"category": CATEGORY}})
		summary = self.sync()
		self.assertIn(f"{PREFIX}-local", self.reasons(summary))
		self.assertFalse(frappe.db.exists("Skill Category", CATEGORY))

	def test_long_license_and_allowed_tools_are_imported(self):
		tools = " ".join(f"Bash(git subcommand{i}:*)" for i in range(40))
		license_text = "Proprietary. Complete terms are in LICENSE.txt. " * 6
		self.assertGreater(len(tools), 600)
		self.assertGreater(len(license_text), 140)
		write_skill(
			self.skills,
			f"{PREFIX}-long",
			frontmatter={"allowed-tools": json.dumps(tools), "license": json.dumps(license_text)},
		)
		summary = self.sync()
		self.assertEqual((summary["created"], summary["skipped"]), (1, []))
		doc = self.skill(f"{PREFIX}-long")
		self.assertEqual((doc.allowed_tools, doc.license), (tools, license_text))
		self.assertEqual(self.sync()["unchanged"], 1)

	def test_limits_on_skills_and_entries(self):
		for index in range(3):
			write_skill(self.skills, f"{PREFIX}-n{index}")
		write_skill(self.skills, f"{PREFIX}-crowded", files={f"f{i}.md": "x" for i in range(6)})
		with mock.patch.object(fsread, "MAX_BUNDLE_ENTRIES", 4):
			summary = self.sync()
		self.assertIn("entries", self.reasons(summary)[f"{PREFIX}-crowded"])
		with mock.patch.object(fsread, "MAX_SKILL_DIRS", 2):
			names, notes = fsread.list_skill_dirs(fsread.open_root(str(self.skills))[0])
		self.assertEqual(len(names), 2)
		self.assertTrue(any("more than 2 skill folders" in note for note in notes))

	def tearDown(self):
		frappe.db.delete("Skill Category", {"name": CATEGORY})
		super().tearDown()


class TestDeletedAndNestedFolders(FolderCase):
	def test_the_mark_goes_when_the_folder_goes_and_the_skill_returns_with_the_folder(self):
		directory = write_skill(self.skills, f"{PREFIX}-gone")
		self.sync()
		frappe.delete_doc("Skill", self.skill(f"{PREFIX}-gone").name, force=True, ignore_permissions=True)
		self.assertEqual(scan.deleted_dirs(APP), {f"{PREFIX}-gone"})
		shutil.rmtree(directory)
		self.sync()
		self.assertEqual(scan.deleted_dirs(APP), set())
		write_skill(self.skills, f"{PREFIX}-gone")
		self.assertEqual(self.sync()["created"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-gone").status, "Active")

	def test_clear_deleted_brings_the_skill_back(self):
		write_skill(self.skills, f"{PREFIX}-again")
		self.sync()
		frappe.delete_doc("Skill", self.skill(f"{PREFIX}-again").name, force=True, ignore_permissions=True)
		self.assertEqual(self.sync(use_cache=True)["created"], 0)
		scan.clear_deleted(APP)
		self.assertEqual(self.sync(use_cache=True)["created"], 1)

	def test_disabling_is_not_deleting(self):
		write_skill(self.skills, f"{PREFIX}-off")
		self.sync()
		doc = self.skill(f"{PREFIX}-off")
		doc.status = "Disabled"
		doc.save(ignore_permissions=True)
		self.assertEqual(scan.deleted_dirs(APP), set())
		self.assertEqual(self.sync()["unchanged"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-off").status, "Disabled")

	def test_a_hook_skill_delete_leaves_no_mark(self):
		frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": f"{PREFIX}-hooked-del",
				"title": "Hooked",
				"description": "d",
				"instructions": "i",
				"source_type": "App Provided",
				"provider_app": APP,
			}
		).insert(ignore_permissions=True)
		frappe.delete_doc("Skill", f"{PREFIX}-hooked-del", force=True, ignore_permissions=True)
		self.assertEqual(scan.deleted_dirs(APP), set())

	def test_a_group_folder_is_a_container_not_an_error_and_the_scan_is_cached(self):
		write_skill(self.skills, f"{PREFIX}-top")
		write_skill(self.skills / f"{PREFIX}-group", f"{PREFIX}-inner")
		with mock.patch.object(scan.frappe, "log_error") as log:
			first = self.sync(use_cache=True)
			second = self.sync(use_cache=True)
		self.assertEqual((first["created"], first["skipped"]), (1, []))
		self.assertEqual(first["containers"], [{"app": APP, "skill": f"{PREFIX}-group"}])
		self.assertIsNone(self.skill(f"{PREFIX}-inner"))
		log.assert_not_called()
		self.assertEqual((second["created"], second["updated"], second["unchanged"]), (0, 0, 0))  # cache hit

	def test_a_folder_with_no_skill_inside_is_still_reported(self):
		(self.skills / f"{PREFIX}-empty").mkdir()
		(self.skills / f"{PREFIX}-empty" / "notes.md").write_text("x", encoding="utf-8")
		summary = self.sync()
		self.assertIn("no readable SKILL.md", self.reasons(summary)[f"{PREFIX}-empty"])

	def test_a_group_folder_with_an_unreadable_top_skill_md_is_not_a_container(self):
		directory = self.skills / f"{PREFIX}-mixed"
		write_skill(directory, f"{PREFIX}-inner")
		outside = self.tmp / "outside.md"
		outside.write_text("x", encoding="utf-8")
		os.symlink(outside, directory / "SKILL.md")
		summary = self.sync()
		self.assertEqual(summary["containers"], [])
		self.assertIn(f"{PREFIX}-mixed", self.reasons(summary))
