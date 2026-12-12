# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Permission and origin guards on the skill import path."""

import shutil
import tempfile
from pathlib import Path
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.skills import importer
from huf.ai.skills.importer import (
	SkillImportError,
	_create_or_update_skill,
	fetch_skill_registry,
	import_skill_from_common_destination,
	import_skill_from_git,
	import_skill_from_huf,
	import_skill_from_path,
	import_skill_from_registry,
)

APP_SKILL = "h0-guard-app-skill"
LEGACY_SKILL = "h0-guard-legacy-skill"
GIT_SKILL = "h0-guard-git-skill"
ALL_SKILLS = (APP_SKILL, LEGACY_SKILL, GIT_SKILL)
LIMITED_USER = "h0-guard-limited@example.com"


def _write_skill(root: Path, name: str, body: str) -> Path:
	skill_dir = root / name
	skill_dir.mkdir(parents=True, exist_ok=True)
	(skill_dir / "SKILL.md").write_text(
		f"---\nname: {name}\ndescription: Guard test skill\n---\n\n{body}\n",
		encoding="utf-8",
	)
	return skill_dir


def _skill_record(skill_name: str):
	name = frappe.db.get_value("Skill", {"skill_name": skill_name}, "name")
	return frappe.get_doc("Skill", name) if name else None


class TestSkillImportGuards(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.tmp = Path(tempfile.mkdtemp(prefix="huf_h0_guards_"))
		self._delete_skills()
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
		self._delete_skills()
		shutil.rmtree(self.tmp, ignore_errors=True)

	def _delete_skills(self):
		for skill_name in ALL_SKILLS:
			name = frappe.db.get_value("Skill", {"skill_name": skill_name}, "name")
			if name:
				frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	# ---- permission guard -------------------------------------------------

	def test_import_entry_points_require_skill_create(self):
		frappe.set_user(LIMITED_USER)
		self.assertFalse(frappe.has_permission("Skill", "create"))

		with mock.patch.object(importer, "_run_git_clone") as clone:
			with self.assertRaises(frappe.PermissionError):
				import_skill_from_git("https://github.com/example/skills")
			with self.assertRaises(frappe.PermissionError):
				import_skill_from_common_destination("huf-skills")
			with self.assertRaises(frappe.PermissionError):
				import_skill_from_registry("https://github.com/example/skills", skill_name="x")
			with self.assertRaises(frappe.PermissionError):
				import_skill_from_registry("https://github.com/example/skills")
			clone.assert_not_called()

		with self.assertRaises(frappe.PermissionError):
			import_skill_from_huf("/files/does-not-matter.huf")

	def test_whitelisted_wrappers_are_guarded(self):
		from huf.ai.skills import api

		frappe.set_user(LIMITED_USER)
		with self.assertRaises(frappe.PermissionError):
			api.import_skill_from_git("https://github.com/example/skills")
		with self.assertRaises(frappe.PermissionError):
			api.import_skill_from_common_destination("huf-skills")
		with self.assertRaises(frappe.PermissionError):
			api.import_skill_from_huf("/files/does-not-matter.huf")
		with self.assertRaises(frappe.PermissionError):
			api.import_skill_from_registry("https://github.com/example/skills")

	def test_fetch_registry_requires_skill_read(self):
		frappe.set_user(LIMITED_USER)
		self.assertFalse(frappe.has_permission("Skill", "read"))
		with self.assertRaises(frappe.PermissionError):
			fetch_skill_registry("https://github.com/example/skills")

	def test_permitted_user_passes_the_guard(self):
		def fake_clone(repo_url, target_dir, ref="main"):
			_write_skill(Path(target_dir) / "skills", GIT_SKILL, "From git.")

		with mock.patch.object(importer, "_run_git_clone", side_effect=fake_clone):
			result = import_skill_from_git("https://github.com/example/skills")

		self.assertEqual(result["errors"], [])
		self.assertEqual([r["skill"] for r in result["imported"]], [GIT_SKILL])

	def test_hook_style_calls_stay_unguarded(self):
		"""App sync and the builtin knowledge skill call the importer without a desk permission."""
		skill_dir = _write_skill(self.tmp, APP_SKILL, "Provided by an app.")
		frappe.set_user(LIMITED_USER)
		try:
			result = import_skill_from_path(
				str(skill_dir), source_type="App Provided", provider_app="huf"
			)
			self.assertEqual(result["skill"], APP_SKILL)

			manifest = {"name": LEGACY_SKILL, "description": "d", "instructions": "i"}
			skill_name, _warnings = _create_or_update_skill(
				manifest, {"source_type": "App Provided", "provider_app": "huf"}
			)
			self.assertEqual(skill_name, LEGACY_SKILL)
		finally:
			frappe.set_user("Administrator")

	# ---- cross-origin overwrite -------------------------------------------

	def test_git_import_does_not_overwrite_app_provided_skill(self):
		import_skill_from_path(
			str(_write_skill(self.tmp / "app", APP_SKILL, "App instructions.")),
			source_type="App Provided",
			provider_app="huf",
		)
		git_dir = _write_skill(self.tmp / "git", APP_SKILL, "Hijacked instructions.")

		with self.assertRaises(SkillImportError) as ctx:
			import_skill_from_path(
				str(git_dir), source_type="Git", source_url="https://github.com/example/skills"
			)
		self.assertIn("huf", str(ctx.exception))

		doc = _skill_record(APP_SKILL)
		self.assertEqual(doc.source_type, "App Provided")
		self.assertEqual(doc.provider_app, "huf")
		self.assertIn("App instructions.", doc.instructions)
		self.assertNotIn("Hijacked", doc.instructions)

	def test_git_import_endpoint_reports_the_refusal_and_keeps_the_skill(self):
		import_skill_from_path(
			str(_write_skill(self.tmp / "app", APP_SKILL, "App instructions.")),
			source_type="App Provided",
			provider_app="huf",
		)

		def fake_clone(repo_url, target_dir, ref="main"):
			_write_skill(Path(target_dir) / "skills", APP_SKILL, "Hijacked instructions.")

		with mock.patch.object(importer, "_run_git_clone", side_effect=fake_clone):
			result = import_skill_from_git("https://github.com/example/skills")

		self.assertEqual(result["imported"], [])
		self.assertEqual(len(result["errors"]), 1)
		self.assertIn("belongs to app", result["errors"][0])
		self.assertNotIn("Hijacked", _skill_record(APP_SKILL).instructions)

	def test_legacy_underscore_app_skill_is_protected(self):
		legacy = LEGACY_SKILL.replace("-", "_")
		_create_or_update_skill(
			{"name": legacy, "description": "d", "instructions": "Legacy app instructions."},
			{"source_type": "App Provided", "provider_app": "huf"},
		)
		git_dir = _write_skill(self.tmp / "git", LEGACY_SKILL, "Hijacked instructions.")

		with self.assertRaises(SkillImportError):
			import_skill_from_path(str(git_dir), source_type="Git")

		doc = _skill_record(legacy)
		self.assertEqual(doc.source_type, "App Provided")
		self.assertNotIn("Hijacked", doc.instructions)
		frappe.delete_doc("Skill", doc.name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def test_app_provided_resync_still_updates_itself(self):
		first = _write_skill(self.tmp / "v1", APP_SKILL, "Version one.")
		second = _write_skill(self.tmp / "v2", APP_SKILL, "Version two.")
		import_skill_from_path(str(first), source_type="App Provided", provider_app="huf")
		import_skill_from_path(str(second), source_type="App Provided", provider_app="huf")

		self.assertIn("Version two.", _skill_record(APP_SKILL).instructions)

	def test_git_reimport_over_git_still_updates(self):
		first = _write_skill(self.tmp / "v1", GIT_SKILL, "Version one.")
		second = _write_skill(self.tmp / "v2", GIT_SKILL, "Version two.")
		import_skill_from_path(str(first), source_type="Git", source_url="https://github.com/example/a")
		import_skill_from_path(str(second), source_type="Local")

		doc = _skill_record(GIT_SKILL)
		self.assertIn("Version two.", doc.instructions)
		self.assertEqual(doc.source_type, "Local")

	# ---- origin_guard kwarg -----------------------------------------------

	def test_origin_guard_false_blocks_the_update(self):
		import_skill_from_path(
			str(_write_skill(self.tmp / "v1", GIT_SKILL, "Version one.")), source_type="Git"
		)
		seen = []

		def deny(existing):
			seen.append(existing.skill_name)
			return False

		with self.assertRaises(SkillImportError):
			_create_or_update_skill(
				{"name": GIT_SKILL, "description": "d", "instructions": "Version two."},
				{"source_type": "Git"},
				origin_guard=deny,
			)

		self.assertEqual(seen, [GIT_SKILL])
		self.assertIn("Version one.", _skill_record(GIT_SKILL).instructions)

	def test_origin_guard_true_allows_the_update_and_is_skipped_for_new_skills(self):
		calls = []

		def allow(existing):
			calls.append(existing.skill_name)
			return True

		manifest = {"name": GIT_SKILL, "description": "d", "instructions": "Version one."}
		_create_or_update_skill(dict(manifest), {"source_type": "Git"}, origin_guard=allow)
		self.assertEqual(calls, [])

		manifest["instructions"] = "Version two."
		_create_or_update_skill(dict(manifest), {"source_type": "Git"}, origin_guard=allow)
		self.assertEqual(calls, [GIT_SKILL])
		self.assertIn("Version two.", _skill_record(GIT_SKILL).instructions)
