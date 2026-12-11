# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""F4 review fixes: who may publish imported source types, and the shared served-file limit."""

from unittest import mock

import frappe

from huf.ai.skills.publishing import limits, validate
from huf.ai.skills.tests.test_skill_publish_rules import PREFIX, RulesCase, _make


class TestImportedSourceTypesNeedASystemManager(RulesCase):
	def _publish_as(self, roles, name, **fields):
		doc = _make(name, **fields)
		doc.publish_over_mcp = 1
		with mock.patch("frappe.get_roles", return_value=roles):
			doc.save(ignore_permissions=True)
		return doc

	def test_git_and_common_destination_skills_are_refused_without_the_role(self):
		for source in ("Git", "Common Destination"):
			with self.subTest(source=source):
				doc = _make(f"imp-{source.lower().replace(' ', '')}", source_type=source)
				doc.publish_over_mcp = 1
				with (
					mock.patch("frappe.get_roles", return_value=["Desk User"]),
					self.assertRaises(frappe.PermissionError),
				):
					doc.save(ignore_permissions=True)
				frappe.clear_messages()

	def test_a_system_manager_can_publish_them(self):
		for source in ("Git", "Common Destination"):
			with self.subTest(source=source):
				doc = self._publish_as(
					["System Manager"], f"sm-{source.lower().replace(' ', '')}", source_type=source
				)
				self.assertEqual(frappe.db.get_value("Skill", doc.name, "publish_over_mcp"), 1)

	def test_a_new_git_skill_cannot_be_inserted_published_without_the_role(self):
		with (
			mock.patch("frappe.get_roles", return_value=["Desk User"]),
			self.assertRaises(frappe.PermissionError),
		):
			_make("insert-git", source_type="Git", publish_over_mcp=1)

	def test_local_skills_are_publishable_without_the_role(self):
		doc = self._publish_as(["Desk User"], "local-anyone")
		self.assertEqual(frappe.db.get_value("Skill", doc.name, "publish_over_mcp"), 1)

	def test_app_provided_skills_are_publishable_without_the_role(self):
		doc = self._publish_as(["Desk User"], "app-anyone", source_type="App Provided", provider_app="huf")
		self.assertEqual(frappe.db.get_value("Skill", doc.name, "publish_over_mcp"), 1)

	def test_a_skill_that_was_already_published_can_still_be_saved_by_an_editor(self):
		doc = self._publish_as(["System Manager"], "keep-git", source_type="Git")
		doc.description = "Edited by someone else"
		with mock.patch("frappe.get_roles", return_value=["Desk User"]):
			doc.save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Skill", doc.name, "description"), "Edited by someone else")

	def test_mcp_skills_still_get_the_mcp_refusal(self):
		doc = self._mcp_skill("still-mcp")
		doc.publish_over_mcp = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		frappe.clear_messages()


class TestServedFileLimitIsShared(RulesCase):
	def _skill(self, rows):
		return frappe.get_doc(
			{
				"doctype": "Skill",
				"skill_name": f"{PREFIX}_lim",
				"description": "d",
				"instructions": "i",
				"skill_files": [{"file_path": f"f/{i:04d}.txt", "content": "x"} for i in range(rows)],
			}
		)

	def test_511_rows_can_be_published_and_512_and_513_cannot(self):
		for rows, ok in ((511, True), (512, False), (513, False)):
			with self.subTest(rows=rows):
				blockers = validate.publish_blockers(self._skill(rows), check_unique=False)
				self.assertEqual(blockers == [], ok, blockers)
				if not ok:
					self.assertIn(f"it has {rows + 1} files including SKILL.md", blockers[0])

	def test_the_validator_follows_the_shared_constant(self):
		with mock.patch.object(limits, "MAX_SERVED_FILES", 3):
			self.assertEqual(validate.publish_blockers(self._skill(2), check_unique=False), [])
			self.assertTrue(validate.publish_blockers(self._skill(3), check_unique=False))

	def test_the_byte_limit_is_checked_too(self):
		with mock.patch.object(limits, "MAX_SERVED_BYTES", 100):
			doc = self._skill(1)
			doc.skill_files[0].content = "x" * 200
			self.assertTrue(validate.publish_blockers(doc, check_unique=False))
