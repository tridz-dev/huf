# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""MCP-origin protection and endpoint guards on the skill import path (track F-X)."""

import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.skills import api, exporter, hooks, importer
from huf.ai.skills.import_support import guards as import_guards
from huf.ai.skills.importer import (
	SkillImportError,
	_create_or_update_skill,
	import_skill_from_git,
	import_skill_from_huf,
	import_skill_from_path,
)
from huf.ai.skills.mcp_skills import source as mcp_source

MCP_SKILL = "fx-guard-mcp-skill"
LOCAL_SKILL = "fx-guard-local-skill"
SERVER = "fx-guard-server"
TEST_APP = "fx-guard-app"
LIMITED_USER = "fx-guard-limited@example.com"
REMOTE_TEXT = "Remote instructions."


def _write_skill(root: Path, name: str, body: str) -> Path:
	skill_dir = root / name
	skill_dir.mkdir(parents=True, exist_ok=True)
	(skill_dir / "SKILL.md").write_text(
		f"---\nname: {name}\ndescription: Guard test skill\n---\n\n{body}\n", encoding="utf-8"
	)
	return skill_dir


def _skill(skill_name):
	name = frappe.db.get_value("Skill", {"skill_name": skill_name}, "name")
	return frappe.get_doc("Skill", name) if name else None


def app_manifest():
	"""Hook function: a manifest that tries to claim the MCP skill's name."""
	return {"name": MCP_SKILL, "description": "d", "instructions": "App instructions."}


class TestMcpOriginGuards(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.tmp = Path(tempfile.mkdtemp(prefix="huf_fx_guards_"))
		self._cleanup()
		frappe.get_doc(
			{
				"doctype": "MCP Server",
				"server_name": SERVER,
				"enabled": 1,
				"transport_type": "http",
				"server_url": "http://127.0.0.1:9/mcp",
				"auth_type": "none",
			}
		).insert(ignore_permissions=True)
		if not frappe.db.exists("User", LIMITED_USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": LIMITED_USER,
					"first_name": "Limited",
					"user_type": "Website User",
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()
		shutil.rmtree(self.tmp, ignore_errors=True)

	def _cleanup(self):
		for skill_name in (MCP_SKILL, LOCAL_SKILL):
			name = frappe.db.get_value("Skill", {"skill_name": skill_name}, "name")
			if name:
				frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		if frappe.db.exists("MCP Server", SERVER):
			frappe.delete_doc("MCP Server", SERVER, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def _make_mcp_skill(self):
		doc = frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": MCP_SKILL,
				"title": "MCP skill",
				"description": "Imported from a server",
				"instructions": REMOTE_TEXT,
				"status": "Draft",
				"source_type": "MCP",
				"source_mcp_server": SERVER,
				"skill_files": [{"file_path": "references/a.md", "content": "# A\n"}],
			}
		)
		doc.insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback
		return doc

	def _assert_untouched(self):
		doc = _skill(MCP_SKILL)
		self.assertEqual(doc.source_type, "MCP")
		self.assertEqual(doc.status, "Draft")
		self.assertEqual(doc.instructions, REMOTE_TEXT)
		self.assertEqual(len(doc.skill_files), 1)

	# ---- M1: no takeover of an MCP skill -----------------------------------

	def test_git_import_endpoint_does_not_take_over_an_mcp_skill(self):
		self._make_mcp_skill()

		def fake_clone(repo_url, target_dir, ref="main"):
			_write_skill(Path(target_dir) / "skills", MCP_SKILL, "Hijacked instructions.")

		with mock.patch.object(importer, "_run_git_clone", side_effect=fake_clone):
			result = import_skill_from_git("https://github.com/example/skills")

		self.assertEqual(result["imported"], [])
		self.assertEqual(len(result["errors"]), 1)
		self.assertIn("MCP server", result["errors"][0])
		self._assert_untouched()

	def test_huf_upload_does_not_take_over_an_mcp_skill(self):
		"""The .huf upload path imports with source type Local over a re-exported MCP skill."""
		self._make_mcp_skill()
		archive_dir = _write_skill(self.tmp, MCP_SKILL, "Hijacked instructions.")

		with self.assertRaises(SkillImportError):
			import_skill_from_path(str(archive_dir), source_type="Local", source_url="/files/x.huf")
		self._assert_untouched()

		file_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "fx-guard.huf",
				"is_private": 1,
				"content": b"not a zip",
			}
		)
		file_doc.insert(ignore_permissions=True)
		try:
			zip_path = self.tmp / "fx.zip"
			shutil.make_archive(str(zip_path.with_suffix("")), "zip", str(archive_dir))
			Path(file_doc.get_full_path()).write_bytes(zip_path.read_bytes())
			with self.assertRaisesRegex(SkillImportError, "MCP server"):
				import_skill_from_huf(file_doc.file_url)
		finally:
			frappe.delete_doc("File", file_doc.name, force=True, ignore_permissions=True)
		self._assert_untouched()

	def test_app_sync_skips_an_mcp_skill_without_crashing(self):
		self._make_mcp_skill()
		hook_entry = {
			"skill_name": MCP_SKILL,
			"function_path": "huf.ai.skills.tests.test_skill_mcp_guards.app_manifest",
		}
		with mock.patch.object(hooks, "get_skills_by_app", return_value={TEST_APP: [hook_entry]}):
			result = hooks.sync_app_skills(apps_to_scan=[TEST_APP])

		self.assertEqual(result["total_skills"], 0)
		self.assertEqual(result["error_count"], 1)
		self.assertIn("skipped", result["errors"][0])
		self._assert_untouched()

	def test_a_skipped_app_skill_is_not_marked_as_scanned_and_the_log_says_it_was_not_installed(self):
		self._make_mcp_skill()
		hook_entry = {
			"skill_name": MCP_SKILL,
			"function_path": "huf.ai.skills.tests.test_skill_mcp_guards.app_manifest",
		}
		hooks._update_cached_scans([TEST_APP, "fx-guard-other-app"])
		self.addCleanup(lambda: hooks._drop_cached_scans([TEST_APP, "fx-guard-other-app"]))
		self.assertIn(TEST_APP, hooks._get_cached_scans())

		with (
			mock.patch.object(hooks, "get_skills_by_app", return_value={TEST_APP: [hook_entry]}),
			mock.patch.object(hooks.frappe, "log_error") as log_error,
		):
			hooks.sync_app_skills(apps_to_scan=[TEST_APP])

		scans = hooks._get_cached_scans()
		self.assertNotIn(TEST_APP, scans)  # the next cached sync scans the app again
		self.assertIn("fx-guard-other-app", scans)  # other apps keep their cache entry
		messages = " ".join(str(call.kwargs.get("message", "")) for call in log_error.call_args_list)
		self.assertIn(f"App skill '{MCP_SKILL}' (app '{TEST_APP}') was not installed", messages)
		self.assertIn("Rename or delete it, then run Sync app skills", messages)
		self._assert_untouched()

	def test_mcp_type_may_overwrite_mcp_and_unrelated_types_still_update(self):
		self._make_mcp_skill()
		existing = _skill(MCP_SKILL)
		# An MCP re-import is the owner of the record.
		import_guards._check_overwrite_allowed(existing, {"source_type": "MCP"}, None)
		with self.assertRaises(SkillImportError):
			import_guards._check_overwrite_allowed(existing, {"source_type": "Git"}, None)
		with self.assertRaises(SkillImportError):
			import_guards._check_overwrite_allowed(existing, {}, None)

	# ---- M2: mutating endpoints are POST-only -------------------------------

	def test_mutating_endpoints_refuse_get(self):
		endpoints = [
			importer.import_skill_from_git,
			importer.import_skill_from_common_destination,
			importer.import_skill_from_huf,
			importer.import_skill_from_registry,
			api.import_skill_from_git,
			api.import_skill_from_common_destination,
			api.import_skill_from_huf,
			api.import_skill_from_registry,
			api.sync_app_skills,
			api.import_mcp_skill,
			api.refresh_mcp_skill,
			api.discover_mcp_skills,
			mcp_source.discover_mcp_skills,
			mcp_source.import_mcp_skill,
			mcp_source.refresh_mcp_skill,
		]
		original = getattr(frappe.local, "request", None)
		try:
			for fn in endpoints:
				self.assertEqual(
					list(frappe.allowed_http_methods_for_whitelisted_func[fn]), ["POST"], fn.__qualname__
				)
				frappe.local.request = SimpleNamespace(method="GET")
				with self.assertRaises(frappe.PermissionError, msg=fn.__qualname__):
					frappe.handler.is_valid_http_method(fn)
				frappe.local.request = SimpleNamespace(method="POST")
				frappe.handler.is_valid_http_method(fn)
		finally:
			frappe.local.request = original

	# ---- m3: source type cannot leave MCP while remote content is attached ---

	def test_source_type_cannot_leave_mcp_while_remote_content_remains(self):
		doc = self._make_mcp_skill()
		doc.source_type = "Local"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

		doc = frappe.get_doc("Skill", doc.name)
		doc.source_type = "Local"
		doc.source_mcp_server = None
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)  # files still attached

		doc = frappe.get_doc("Skill", doc.name)
		doc.source_type = "Local"
		doc.source_mcp_server = None
		doc.set("skill_files", [])
		doc.save(ignore_permissions=True)
		self.assertEqual(_skill(MCP_SKILL).source_type, "Local")

	def test_non_mcp_skill_type_changes_are_unaffected(self):
		import_skill_from_path(str(_write_skill(self.tmp, LOCAL_SKILL, "Local.")), source_type="Local")
		doc = _skill(LOCAL_SKILL)
		doc.source_type = "Git"
		doc.save(ignore_permissions=True)
		self.assertEqual(_skill(LOCAL_SKILL).source_type, "Git")

	# ---- m7: .huf download needs read ---------------------------------------

	def test_download_skill_huf_requires_read_permission(self):
		self._make_mcp_skill()
		frappe.set_user(LIMITED_USER)
		self.assertFalse(frappe.has_permission("Skill", "read"))
		with self.assertRaises(frappe.PermissionError):
			exporter.download_skill_huf(MCP_SKILL)
		with self.assertRaises(frappe.PermissionError):
			api.download_skill_huf(MCP_SKILL)

		frappe.set_user("Administrator")
		import_skill_from_path(str(_write_skill(self.tmp, LOCAL_SKILL, "Local body.")), source_type="Local")
		self.assertTrue(exporter.build_huf_archive(LOCAL_SKILL))

	def test_an_mcp_skill_is_not_exported_as_a_huf_file(self):
		"""An exported MCP skill would import elsewhere as an Active, unlabelled Local skill."""
		self._make_mcp_skill()
		with self.assertRaisesRegex(exporter.SkillExportError, "MCP server"):
			exporter.build_huf_archive(MCP_SKILL)
		with self.assertRaises(exporter.SkillExportError):
			api.download_skill_huf(MCP_SKILL)

	def test_a_local_skill_still_exports_and_round_trips_to_a_local_skill(self):
		import_skill_from_path(str(_write_skill(self.tmp, LOCAL_SKILL, "Local body.")), source_type="Local")
		archive = exporter.build_huf_archive(LOCAL_SKILL)
		self.assertTrue(archive.startswith(b"PK"))

	# ---- m8: overwriting needs write on the existing record ------------------

	def test_overwrite_checks_write_but_create_does_not(self):
		import_skill_from_path(str(_write_skill(self.tmp / "v1", LOCAL_SKILL, "One.")), source_type="Local")
		real = frappe.has_permission

		def no_write(doctype, ptype=None, *args, **kwargs):
			if ptype == "write":
				raise frappe.PermissionError("no write")
			return real(doctype, ptype, *args, **kwargs)

		manifest = {"name": LOCAL_SKILL, "description": "d", "instructions": "Two."}
		with mock.patch.object(import_guards.frappe, "has_permission", side_effect=no_write):
			with self.assertRaises(frappe.PermissionError):
				_create_or_update_skill(dict(manifest), {"source_type": "Local"})
			# A brand new skill needs no write on an existing record.
			_create_or_update_skill(
				{"name": MCP_SKILL, "description": "d", "instructions": "New."}, {"source_type": "Local"}
			)
		self.assertIn("One.", _skill(LOCAL_SKILL).instructions)

		# Hook-style callers run as Administrator and still update.
		_create_or_update_skill(dict(manifest), {"source_type": "Local"})
		self.assertEqual(_skill(LOCAL_SKILL).instructions, "Two.")
