# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Import, refresh and edit round trip against a REAL Frappe v16.64+ MCP server. A Frappe site test.

Skipped unless ``HUF_FRAPPE_MCP_URL`` and ``HUF_FRAPPE_MCP_AUTH_FILE`` are set (see
``test_mcp_skill_frappe_live.py``). The edit step also needs ``HUF_FRAPPE_MCP_FIXTURE_SKILLS_DIR``: the
``skills`` folder of the throwaway ``skillsfixture`` app on that server, which this test changes and
restores. Run it on the client site::

    bench --site <client-site> run-tests --app huf --module huf.ai.tests.test_mcp_skill_frappe_import_live
"""

import os
import unittest
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.skills.mcp_skills import source as mcp_source

URL = os.environ.get("HUF_FRAPPE_MCP_URL", "")
AUTH_FILE = os.environ.get("HUF_FRAPPE_MCP_AUTH_FILE", "")
FIXTURE_SKILLS = os.environ.get("HUF_FRAPPE_MCP_FIXTURE_SKILLS_DIR", "")
SERVER = "l2-frappe-live"
STUDIO = "skill://frappe/studio-app-building/SKILL.md"
NOTES = "skill://skillsfixture/fx-notes/SKILL.md"
STUDIO_FILES = ["BUILT_IN_COMPONENTS.md", "DESIGN.md", "ROUTING.md", "RULES.md"]


def _auth_header() -> str:
	for line in Path(AUTH_FILE).read_text(encoding="utf-8").splitlines():
		key, _sep, value = line.partition("=")
		if key == "PROBE_AUTH_HEADER":
			return value
	return Path(AUTH_FILE).read_text(encoding="utf-8").strip()


@unittest.skipUnless(URL and AUTH_FILE, "set HUF_FRAPPE_MCP_URL and HUF_FRAPPE_MCP_AUTH_FILE to run")
class TestMcpSkillImportFromRealFrappe(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()
		frappe.get_doc(
			{
				"doctype": "MCP Server",
				"server_name": SERVER,
				"enabled": 1,
				"transport_type": "http",
				"server_url": URL,
				"timeout_seconds": 30,
				"auth_type": "api_key",
				"auth_header_name": "Authorization",
				"auth_header_value": _auth_header(),
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()  # nosemgrep: the importer commits and rolls back on its own
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		for name in frappe.get_all("Skill", filters={"source_mcp_server": SERVER}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		if frappe.db.exists("MCP Server", SERVER):
			frappe.delete_doc("MCP Server", SERVER, force=True, ignore_permissions=True)
		frappe.db.delete("Skill Import Log", {"source_url": ["like", f"{SERVER}%"]})
		frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback

	def test_the_frappe_studio_skill_imports_with_all_its_reference_files(self):
		result = mcp_source.import_mcp_skill(SERVER, STUDIO)

		doc = frappe.get_doc("Skill", result["skill"])
		self.assertEqual((doc.status, doc.source_type, doc.discovery_mode), ("Draft", "MCP", "sep2640"))
		self.assertEqual(sorted(row.file_path for row in doc.skill_files), STUDIO_FILES)
		self.assertTrue(all(row.digest.startswith("sha256:") for row in doc.skill_files))
		self.assertEqual(result["files_skipped"], [])
		self.assertFalse(mcp_source.refresh_mcp_skill(doc.name)["changed"])  # nothing changed on the server

	def test_an_edit_on_the_server_shows_up_as_a_diff_of_that_one_file(self):
		if not FIXTURE_SKILLS:
			self.skipTest("set HUF_FRAPPE_MCP_FIXTURE_SKILLS_DIR to edit a file on the server")
		target = Path(FIXTURE_SKILLS) / "fx-notes" / "references" / "my notes.md"
		original = target.read_text(encoding="utf-8")
		self.addCleanup(lambda: target.write_text(original, encoding="utf-8"))
		doc = frappe.get_doc("Skill", mcp_source.import_mcp_skill(SERVER, NOTES)["skill"])
		self.assertEqual(
			sorted(r.file_path for r in doc.skill_files), ["references/café.md", "references/my notes.md"]
		)
		self.assertFalse(mcp_source.refresh_mcp_skill(doc.name)["changed"])

		target.write_text(original + "Edited on the server.\n", encoding="utf-8")
		diff = mcp_source.refresh_mcp_skill(doc.name)

		self.assertTrue(diff["changed"] and not diff["applied"])
		self.assertEqual(diff["diff"]["changed"], ["references/my notes.md"])
		self.assertEqual((diff["diff"]["added"], diff["diff"]["removed"]), ([], []))
		self.assertFalse(diff["diff"]["instructions_changed"])
		applied = mcp_source.refresh_mcp_skill(doc.name, apply=1)
		self.assertTrue(applied["applied"])
		stored = {r.file_path: r.content for r in frappe.get_doc("Skill", doc.name).skill_files}
		self.assertTrue(stored["references/my notes.md"].endswith("Edited on the server.\n"))
