# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""The app ``skills/`` folder scan: safety, origin guards, lifecycle and cache."""

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.skills import hooks
from huf.ai.skills.app_folders import fsread, scan
from huf.ai.skills.app_folders.guard import is_file_backed

APP = "l4a-test-app"
OTHER_APP = "l4a-other-app"
PREFIX = "l4a-fold"


def write_skill(
	skills: Path, name: str, *, frontmatter: dict | None = None, body="Do the thing.\n", files=None
):
	directory = skills / name
	directory.mkdir(parents=True, exist_ok=True)
	fields = {"name": name, "description": f"The {name} skill.", **(frontmatter or {})}
	lines = ["---"]
	for key, value in fields.items():
		if isinstance(value, dict):
			lines.append(f"{key}:")
			lines.extend(f"  {k}: {json.dumps(v)}" for k, v in value.items())
		else:
			lines.append(f"{key}: {value}")
	lines += ["---", body]
	(directory / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
	for rel, text in (files or {}).items():
		target = directory / rel
		target.parent.mkdir(parents=True, exist_ok=True)
		target.write_text(text, encoding="utf-8")
	return directory


class FolderCase(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.tmp = Path(tempfile.mkdtemp(prefix="huf_l4a_folders_"))
		self.skills = self.tmp / APP / "skills"
		self.skills.mkdir(parents=True)
		self.roots = {APP: self.tmp / APP, OTHER_APP: self.tmp / OTHER_APP}
		real_source = frappe.get_app_source_path
		real_installed = frappe.get_installed_apps()

		def source_path(app, *joins):
			if app in self.roots:
				return str(self.roots[app].joinpath(*joins))
			return real_source(app, *joins)

		self._patches = [
			mock.patch.object(frappe, "get_app_source_path", side_effect=source_path),
			mock.patch.object(scan, "_installed_apps", side_effect=lambda: [*real_installed, APP, OTHER_APP]),
		]
		for patcher in self._patches:
			patcher.start()
		self._cleanup()

	def tearDown(self):
		for patcher in self._patches:
			patcher.stop()
		frappe.set_user("Administrator")
		self._cleanup()
		shutil.rmtree(self.tmp, ignore_errors=True)

	def _cleanup(self):
		for name in frappe.get_all("Skill", filters={"skill_name": ["like", f"{PREFIX}%"]}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		for app in (APP, OTHER_APP):
			scan.clear_deleted(app)  # test cleanup deletes records; those are not administrator decisions
		scan.forget_folder_scans([APP, OTHER_APP])

	def sync(self, **kwargs):
		kwargs.setdefault("use_cache", False)
		return scan.sync_app_skill_folders([APP], **kwargs)

	def skill(self, name):
		found = frappe.db.get_value("Skill", {"skill_name": name}, "name")
		return frappe.get_doc("Skill", found) if found else None

	def reasons(self, summary):
		return {item["skill"]: item["reason"] for item in summary["skipped"]}


class TestImport(FolderCase):
	def test_a_folder_skill_becomes_an_app_provided_record(self):
		write_skill(
			self.skills,
			f"{PREFIX}-one",
			frontmatter={
				"license": "MIT",
				"compatibility": "Needs git",
				"allowed-tools": "Read",
				"metadata": {
					"title": "One",
					"category": "Developer Tools",
					"version": "2.0",
					"author": "Acme",
					"team": "x",
				},
			},
			files={"references/a.md": "# A\n", "scripts/run.py": "print('x')\n"},
		)
		summary = self.sync()
		self.assertEqual((summary["created"], summary["skipped"]), (1, []))
		doc = self.skill(f"{PREFIX}-one")
		self.assertEqual(doc.source_type, "App Provided")
		self.assertEqual(doc.provider_app, APP)
		self.assertEqual(doc.source_path, f"skills/{PREFIX}-one")
		self.assertEqual((doc.status, doc.auto_load, doc.publish_over_mcp), ("Active", 0, 0))
		self.assertEqual(
			(doc.title, doc.version, doc.author, doc.skill_category),
			("One", "2.0", "Acme", "Developer Tools"),
		)
		self.assertEqual((doc.license, doc.compatibility, doc.allowed_tools), ("MIT", "Needs git", "Read"))
		self.assertEqual(frappe.parse_json(doc.skill_metadata), {"team": "x"})
		self.assertEqual(
			sorted((row.file_path, row.content) for row in doc.skill_files),
			[("references/a.md", "# A\n"), ("scripts/run.py", "print('x')\n")],
		)
		self.assertTrue(doc.instructions.startswith("Do the thing."))
		self.assertTrue(is_file_backed(doc))

	def test_title_falls_back_to_the_name(self):
		write_skill(self.skills, f"{PREFIX}-two-words")
		self.sync()
		self.assertEqual(self.skill(f"{PREFIX}-two-words").title, "L4A Fold Two Words")

	def test_a_second_scan_changes_nothing(self):
		write_skill(self.skills, f"{PREFIX}-stable", files={"a.md": "x"})
		self.sync()
		again = self.sync()
		self.assertEqual((again["created"], again["updated"], again["unchanged"]), (0, 0, 1))

	def test_an_admin_choice_survives_a_rescan(self):
		write_skill(self.skills, f"{PREFIX}-keep")
		self.sync()
		doc = self.skill(f"{PREFIX}-keep")
		doc.auto_load = 1
		doc.status = "Disabled"
		doc.save(ignore_permissions=True)
		(self.skills / f"{PREFIX}-keep" / "SKILL.md").write_text(
			f"---\nname: {PREFIX}-keep\ndescription: Changed.\n---\nNew body\n", encoding="utf-8"
		)
		self.assertEqual(self.sync()["updated"], 1)
		doc = self.skill(f"{PREFIX}-keep")
		self.assertEqual((doc.auto_load, doc.status, doc.description), (1, "Disabled", "Changed."))


class TestSafety(FolderCase):
	def test_a_symlinked_skill_directory_is_not_read(self):
		real = self.tmp / "elsewhere"
		write_skill(real, f"{PREFIX}-real")
		os.symlink(real / f"{PREFIX}-real", self.skills / f"{PREFIX}-link")
		summary = self.sync()
		self.assertIsNone(self.skill(f"{PREFIX}-link"))
		self.assertIn(f"{PREFIX}-link", self.reasons(summary))

	def test_symlinked_and_hidden_files_inside_a_skill_are_ignored(self):
		secret = self.tmp / "secret.txt"
		secret.write_text("TOP-SECRET", encoding="utf-8")
		directory = write_skill(
			self.skills, f"{PREFIX}-inside", files={".hidden/x.md": "h", ".env": "e", "ok.md": "ok"}
		)
		os.symlink(secret, directory / "leak.md")
		os.symlink(self.tmp, directory / "linkdir")
		summary = self.sync()
		self.assertEqual(summary["skipped"], [])
		doc = self.skill(f"{PREFIX}-inside")
		self.assertEqual([row.file_path for row in doc.skill_files], ["ok.md"])
		self.assertNotIn("TOP-SECRET", doc.instructions)
		self.assertFalse(doc.files_incomplete)

	def test_a_symlinked_skill_md_makes_the_skill_unusable(self):
		directory = self.skills / f"{PREFIX}-linkmd"
		directory.mkdir()
		source = self.tmp / "outside.md"
		source.write_text(f"---\nname: {PREFIX}-linkmd\ndescription: d\n---\nbody", encoding="utf-8")
		os.symlink(source, directory / "SKILL.md")
		summary = self.sync()
		self.assertIsNone(self.skill(f"{PREFIX}-linkmd"))
		self.assertIn("no readable SKILL.md", self.reasons(summary)[f"{PREFIX}-linkmd"])

	def test_a_fifo_is_ignored_and_does_not_block(self):
		directory = write_skill(self.skills, f"{PREFIX}-fifo", files={"ok.md": "ok"})
		os.mkfifo(directory / "pipe")
		summary = self.sync()
		self.assertEqual(summary["skipped"], [])
		self.assertEqual([row.file_path for row in self.skill(f"{PREFIX}-fifo").skill_files], ["ok.md"])

	def test_large_binary_and_long_path_files_are_left_out_and_flagged(self):
		deep = "/".join(["d" * 30] * 5) + "/file.md"  # over 140 characters
		directory = write_skill(self.skills, f"{PREFIX}-partial", files={"ok.md": "ok", deep: "deep"})
		(directory / "big.md").write_text("x" * (fsread.MAX_FILE_BYTES + 1), encoding="utf-8")
		(directory / "bin.dat").write_bytes(b"\x00\x01\x02binary")
		(directory / "latin.md").write_bytes("caf\xe9".encode("latin-1"))
		summary = self.sync()
		doc = self.skill(f"{PREFIX}-partial")
		self.assertEqual([row.file_path for row in doc.skill_files], ["ok.md"])
		self.assertTrue(doc.files_incomplete)
		text = " ".join(item["reason"] for item in summary["skipped"])
		for fragment in ("big.md", "bin.dat", "latin.md", "path is over 140"):
			self.assertIn(fragment, text)

	def test_an_app_with_anything_left_out_is_scanned_again(self):
		directory = write_skill(self.skills, f"{PREFIX}-again")
		(directory / "bin.dat").write_bytes(b"\x00")
		self.assertTrue(self.sync(use_cache=True)["skipped"])
		second = self.sync(use_cache=True)
		self.assertEqual(second["unchanged"], 1)  # looked at again, not served from the cache

	def test_too_many_files_makes_the_skill_unusable(self):
		directory = write_skill(self.skills, f"{PREFIX}-many")
		for index in range(fsread.MAX_FILES + 1):
			(directory / f"f{index}.md").write_text("x", encoding="utf-8")
		summary = self.sync()
		self.assertIsNone(self.skill(f"{PREFIX}-many"))
		self.assertIn("more than 512 files", self.reasons(summary)[f"{PREFIX}-many"])

	def test_a_symlinked_skills_folder_is_refused_and_records_are_kept(self):
		write_skill(self.skills, f"{PREFIX}-kept")
		self.sync()
		real = self.tmp / "real-skills"
		self.skills.rename(real)
		os.symlink(real, self.skills)
		summary = self.sync()
		self.assertIn("symlink", self.reasons(summary)[APP])
		self.assertEqual(self.skill(f"{PREFIX}-kept").status, "Active")


class TestValidation(FolderCase):
	def test_invalid_skills_are_skipped_with_a_reason_and_logged(self):
		write_skill(self.skills, f"{PREFIX}-mismatch", frontmatter={"name": f"{PREFIX}-other"})
		write_skill(self.skills, f"{PREFIX}-nodesc", frontmatter={"description": "''"})
		write_skill(self.skills, f"{PREFIX}-longcompat", frontmatter={"compatibility": "c" * 501})
		write_skill(self.skills, f"{PREFIX}-badmeta", frontmatter={"metadata": {"n": 1}})
		bare = self.skills / f"{PREFIX}-nofront"
		bare.mkdir()
		(bare / "SKILL.md").write_text("no frontmatter", encoding="utf-8")
		with mock.patch.object(frappe, "log_error") as log:
			summary = self.sync()
		reasons = self.reasons(summary)
		self.assertIn("match its directory", reasons[f"{PREFIX}-mismatch"])
		for name in ("nodesc", "longcompat", "badmeta", "nofront"):
			self.assertIn("invalid skill", reasons[f"{PREFIX}-{name}"], name)
			self.assertIsNone(self.skill(f"{PREFIX}-{name}"))
		self.assertEqual(summary["created"], 0)
		self.assertTrue(log.called)
		self.assertIn(f"{PREFIX}-mismatch", log.call_args.kwargs["message"])


class TestOriginGuards(FolderCase):
	def _record(self, name, **fields):
		return frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": name,
				"title": name,
				"description": "d",
				"instructions": "KEEP",
				**fields,
			}
		).insert(ignore_permissions=True)

	def test_a_local_record_is_never_overwritten(self):
		self._record(f"{PREFIX}-local")
		write_skill(self.skills, f"{PREFIX}-local", body="REPLACED")
		summary = self.sync()
		self.assertEqual(self.skill(f"{PREFIX}-local").instructions, "KEEP")
		self.assertEqual(self.skill(f"{PREFIX}-local").source_type, "Local")
		self.assertIn(f"{PREFIX}-local", self.reasons(summary))

	def test_an_mcp_record_is_never_overwritten(self):
		frappe.get_doc(
			{
				"doctype": "MCP Server",
				"server_name": "l4a-fold-server",
				"enabled": 1,
				"transport_type": "http",
				"server_url": "http://127.0.0.1:9/mcp",
				"auth_type": "none",
			}
		).insert(ignore_permissions=True)
		try:
			self._record(
				f"{PREFIX}-mcp", source_type="MCP", source_mcp_server="l4a-fold-server", status="Draft"
			)
			write_skill(self.skills, f"{PREFIX}-mcp", body="REPLACED")
			summary = self.sync()
			doc = self.skill(f"{PREFIX}-mcp")
			self.assertEqual((doc.source_type, doc.instructions, doc.status), ("MCP", "KEEP", "Draft"))
			self.assertIn(f"{PREFIX}-mcp", self.reasons(summary))
		finally:
			frappe.delete_doc("Skill", f"{PREFIX}-mcp", force=True, ignore_permissions=True)
			frappe.delete_doc("MCP Server", "l4a-fold-server", force=True, ignore_permissions=True)

	def test_another_apps_record_is_never_overwritten(self):
		write_skill(self.skills, f"{PREFIX}-shared", body="FIRST")
		self.sync()
		other_skills = self.roots[OTHER_APP] / "skills"
		write_skill(other_skills, f"{PREFIX}-shared", body="SECOND")
		summary = scan.sync_app_skill_folders([OTHER_APP], use_cache=False)
		doc = self.skill(f"{PREFIX}-shared")
		self.assertEqual(doc.provider_app, APP)
		self.assertTrue(doc.instructions.startswith("FIRST"))
		self.assertIn(f"{PREFIX}-shared", self.reasons(summary))

	def test_a_hook_declared_skill_wins_over_its_folder(self):
		write_skill(self.skills, f"{PREFIX}-hooked")
		summary = self.sync(hook_names={f"{PREFIX.replace('-', '_')}_hooked"})
		self.assertEqual((summary["created"], summary["skipped"]), (0, []))
		self.assertIsNone(self.skill(f"{PREFIX}-hooked"))

	def test_the_hook_takes_over_a_record_the_folder_made_earlier(self):
		write_skill(self.skills, f"{PREFIX}-handover")
		self.sync()
		scan.release_to_hook(f"{PREFIX}-handover")
		doc = self.skill(f"{PREFIX}-handover")
		self.assertFalse(is_file_backed(doc))
		doc.instructions = "From the hook"
		doc.save(ignore_permissions=True)  # no longer read-only


class TestLifecycle(FolderCase):
	def test_a_vanished_folder_disables_the_record_and_keeps_it(self):
		write_skill(self.skills, f"{PREFIX}-gone")
		write_skill(self.skills, f"{PREFIX}-stays")
		self.sync()
		shutil.rmtree(self.skills / f"{PREFIX}-gone")
		summary = self.sync()
		self.assertEqual(summary["disabled"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-gone").status, "Disabled")
		self.assertEqual(self.skill(f"{PREFIX}-stays").status, "Active")

	def test_a_missing_skills_folder_disables_everything_it_made(self):
		write_skill(self.skills, f"{PREFIX}-all")
		self.sync()
		shutil.rmtree(self.skills)
		self.assertEqual(self.sync()["disabled"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-all").status, "Disabled")

	def test_an_uninstalled_app_s_skills_are_disabled_by_a_full_scan(self):
		write_skill(self.skills, f"{PREFIX}-uninstalled")
		self.sync()
		installed = [app for app in frappe.get_installed_apps() if app != APP]
		with mock.patch.object(scan, "_installed_apps", return_value=installed):
			summary = scan.sync_app_skill_folders(None, use_cache=False)
		self.assertGreaterEqual(summary["disabled"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-uninstalled").status, "Disabled")

	def test_editing_a_file_invalidates_the_cache(self):
		directory = write_skill(self.skills, f"{PREFIX}-cached", files={"a.md": "one"})
		self.assertEqual(self.sync(use_cache=True)["created"], 1)
		quiet = self.sync(use_cache=True)
		self.assertEqual((quiet["created"], quiet["updated"], quiet["unchanged"]), (0, 0, 0))  # cache hit
		target = directory / "a.md"
		target.write_text("two", encoding="utf-8")  # same size: only the mtime moves
		later = time.time() + 5
		os.utime(target, (later, later))
		self.assertEqual(self.sync(use_cache=True)["updated"], 1)
		self.assertEqual(self.skill(f"{PREFIX}-cached").skill_files[0].content, "two")

	def test_the_kill_switch_turns_the_scan_off(self):
		write_skill(self.skills, f"{PREFIX}-off")
		with mock.patch.dict(frappe.conf, {scan.KILL_SWITCH: 0}):
			summary = self.sync()
		self.assertFalse(summary["enabled"])
		self.assertIsNone(self.skill(f"{PREFIX}-off"))

	def test_the_hook_sync_never_deletes_a_folder_record(self):
		write_skill(self.skills, f"{PREFIX}-survivor")
		self.sync()
		with (
			mock.patch.object(hooks, "get_skills_by_app", return_value={}),
			mock.patch.object(hooks, "_declared_hook_names", return_value=set()),
			mock.patch.object(scan, "sync_app_skill_folders", return_value={"skipped": []}),
		):
			hooks.sync_app_skills(apps_to_scan=None, use_cache=False)
			hooks.sync_app_skills(apps_to_scan=[APP], use_cache=False)
		self.assertIsNotNone(self.skill(f"{PREFIX}-survivor"))


class TestReadOnlyRecords(FolderCase):
	def _imported(self):
		write_skill(self.skills, f"{PREFIX}-ro", files={"a.md": "one"})
		self.sync()
		return self.skill(f"{PREFIX}-ro")

	def test_content_and_files_cannot_be_edited(self):
		for change in (
			lambda d: setattr(d, "instructions", "edited"),
			lambda d: setattr(d, "description", "edited"),
			lambda d: setattr(d, "license", "GPL"),
			lambda d: setattr(d, "skill_metadata", '{"a": "b"}'),
			lambda d: setattr(d, "source_path", ""),
			lambda d: setattr(d, "source_type", "Local"),
			lambda d: setattr(d, "provider_app", OTHER_APP),
			lambda d: d.skill_files[0].__setattr__("content", "edited"),
			lambda d: d.append("skill_files", {"file_path": "b.md", "content": "new"}),
		):
			doc = self._imported()
			change(doc)
			with self.assertRaises(frappe.ValidationError):
				doc.save(ignore_permissions=True)
			frappe.db.rollback()
			self._cleanup()

	def test_administration_fields_stay_editable(self):
		doc = self._imported()
		doc.auto_load = 1
		doc.status = "Disabled"
		doc.skill_icon = "star"
		doc.save(ignore_permissions=True)
		doc.reload()
		self.assertEqual((doc.auto_load, doc.status, doc.skill_icon), (1, "Disabled", "star"))

	def test_a_file_backed_record_cannot_be_forged_by_hand(self):
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{
					"doctype": "Skill",
					"skill_name": f"{PREFIX}-forged",
					"title": "f",
					"source_type": "App Provided",
					"provider_app": APP,
					"source_path": f"skills/{PREFIX}-forged",
				}
			).insert(ignore_permissions=True)

	def test_an_existing_record_cannot_be_turned_into_a_file_backed_one(self):
		doc = frappe.get_doc(
			{"doctype": "Skill", "skill_name": f"{PREFIX}-plain", "title": "p", "description": "d"}
		).insert(ignore_permissions=True)
		doc.source_type = "App Provided"
		doc.provider_app = APP
		doc.source_path = f"skills/{PREFIX}-plain"
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)
