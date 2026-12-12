# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""The patch that unpublishes MCP-origin and unconfirmed converted skills."""

import frappe

from huf.ai.skills.mcp_skills.diff import sha256_normalized
from huf.ai.skills.tests.test_skill_publish_rules import REMOTE_TEXT, RulesCase, _make
from huf.patches.v1 import unpublish_unconfirmed_mcp_skills as patch


class TestUnpublishPatch(RulesCase):
	def _published(self, doc, **fields):
		"""Set the state a pre-rules install could hold, straight in the database."""
		frappe.db.set_value("Skill", doc.name, {"publish_over_mcp": 1, **fields})
		return doc.name

	def _flag(self, name):
		return frappe.db.get_value("Skill", name, "publish_over_mcp")

	def test_unpublishes_what_should_never_have_been_published_and_only_that(self):
		mcp = self._published(self._mcp_skill("p-mcp"))
		unflagged = self._published(_make("p-unflagged"), local_baseline="sha256:" + "0" * 64)
		flagged = self._published(_make("p-flagged"), converted_from_mcp=1)
		same_text = self._published(
			_make("p-same", instructions=REMOTE_TEXT),
			converted_from_mcp=1,
			confirm_publish_converted=1,
			converted_instructions_digest=sha256_normalized(REMOTE_TEXT),
		)
		confirmed = self._published(
			_make("p-confirmed", instructions="Rewritten locally."),
			converted_from_mcp=1,
			confirm_publish_converted=1,
			converted_instructions_digest=sha256_normalized(REMOTE_TEXT),
		)
		ordinary = self._published(_make("p-ordinary"))

		patch.execute()

		for name in (mcp, unflagged, flagged, same_text):
			with self.subTest(name=name):
				self.assertEqual(self._flag(name), 0)
				comments = frappe.get_all(
					"Comment", filters={"reference_doctype": "Skill", "reference_name": name}, pluck="content"
				)
				self.assertTrue(any("No longer published over MCP" in text for text in comments))
		self.assertEqual(self._flag(confirmed), 1)
		self.assertEqual(self._flag(ordinary), 1)

	def test_running_it_again_changes_nothing(self):
		name = self._published(_make("p-twice"), converted_from_mcp=1)
		patch.execute()
		modified = frappe.db.get_value("Skill", name, "modified")
		comments = frappe.db.count("Comment", {"reference_doctype": "Skill", "reference_name": name})
		patch.execute()
		self.assertEqual(frappe.db.get_value("Skill", name, "modified"), modified)
		self.assertEqual(
			frappe.db.count("Comment", {"reference_doctype": "Skill", "reference_name": name}), comments
		)

	def test_the_patch_is_registered(self):
		from pathlib import Path

		listed = (Path(patch.__file__).resolve().parents[2] / "patches.txt").read_text().splitlines()
		self.assertEqual(listed.count("huf.patches.v1.unpublish_unconfirmed_mcp_skills"), 1)
