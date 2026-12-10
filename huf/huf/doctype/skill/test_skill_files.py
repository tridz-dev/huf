# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.huf.doctype.skill.skill import (
	DEFAULT_MAX_SKILL_TOTAL_BYTES,
	MAX_SKILL_FILE_BYTES,
	MAX_SKILL_FILE_ROWS,
	get_skill_files_total_limit,
	skill_file_path_error,
)

MCP_SERVER_NAME = "_Test Skill Files MCP"


def _skill(files=None, **overrides):
	"""An unsaved Skill document; ``validate()`` can be called on it directly."""
	data = {
		"doctype": "Skill",
		"title": "Skill Files Test",
		"skill_name": "skill-files-test",
		"source_type": "Local",
		"skill_files": files or [],
	}
	data.update(overrides)
	return frappe.get_doc(data)


def _file(path="references/api.md", content="# API\n"):
	return {"doctype": "Skill File", "file_path": path, "content": content}


class TestSkillFilePaths(IntegrationTestCase):
	def test_valid_paths_accepted(self):
		for path in (
			"references/api.md",
			"a.txt",
			"templates/deep/er/file.json",
			"dir/SKILL.md",
			"My File.md",
		):
			self.assertIsNone(skill_file_path_error(path), path)
			_skill([_file(path)]).validate()

	def test_invalid_paths_rejected(self):
		bad = [
			"",
			" references/a.md",
			"/etc/passwd",
			"C:/windows/a.md",
			"../secret.md",
			"references/../../secret.md",
			"references/./a.md",
			"references//a.md",
			"references/",
			"references\\a.md",
			"..\\a.md",
			"a\x00b.md",
			"a\nb.md",
			"SKILL.md",
			"skill.md",
		]
		for path in bad:
			self.assertIsNotNone(skill_file_path_error(path), repr(path))
			with self.assertRaises(frappe.ValidationError, msg=repr(path)):
				_skill([_file(path)]).validate()

	def test_duplicate_paths_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			_skill([_file("a.md"), _file("a.md")]).validate()


class TestSkillFileLimits(IntegrationTestCase):
	def test_per_file_cap(self):
		_skill([_file("ok.md", "x" * MAX_SKILL_FILE_BYTES)]).validate()
		with self.assertRaises(frappe.ValidationError):
			_skill([_file("big.md", "x" * (MAX_SKILL_FILE_BYTES + 1))]).validate()

	def test_per_file_cap_counts_bytes_not_characters(self):
		# 3 bytes per character in UTF-8
		content = "\u20ac" * (MAX_SKILL_FILE_BYTES // 3 + 1)
		with self.assertRaises(frappe.ValidationError):
			_skill([_file("wide.md", content)]).validate()

	def test_size_is_measured_not_trusted(self):
		skill = _skill([{**_file("a.md", "hello"), "size": 1}])
		skill.validate()
		self.assertEqual(skill.skill_files[0].size, 5)

	def test_row_cap(self):
		files = [_file(f"f{i}.md", "") for i in range(MAX_SKILL_FILE_ROWS)]
		_skill(files).validate()
		files.append(_file("one-too-many.md", ""))
		with self.assertRaises(frappe.ValidationError):
			_skill(files).validate()

	def test_total_cap_default(self):
		self.assertEqual(get_skill_files_total_limit(), DEFAULT_MAX_SKILL_TOTAL_BYTES)
		chunk = "x" * MAX_SKILL_FILE_BYTES
		count = DEFAULT_MAX_SKILL_TOTAL_BYTES // MAX_SKILL_FILE_BYTES
		_skill([_file(f"f{i}.md", chunk) for i in range(count)]).validate()
		with self.assertRaises(frappe.ValidationError):
			_skill([_file(f"f{i}.md", chunk) for i in range(count)] + [_file("extra.md", "x")]).validate()

	def test_total_cap_from_site_config(self):
		with patch.dict(frappe.conf, {"huf_mcp_skill_max_bytes": 1000}):
			self.assertEqual(get_skill_files_total_limit(), 1000)
			_skill([_file("a.md", "x" * 600), _file("b.md", "x" * 400)]).validate()
			with self.assertRaises(frappe.ValidationError):
				_skill([_file("a.md", "x" * 600), _file("b.md", "x" * 401)]).validate()

	def test_invalid_site_config_falls_back_to_default(self):
		for value in ("not-a-number", 0, -5, None):
			with patch.dict(frappe.conf, {"huf_mcp_skill_max_bytes": value}):
				self.assertEqual(get_skill_files_total_limit(), DEFAULT_MAX_SKILL_TOTAL_BYTES, repr(value))


class TestSkillMcpOrigin(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("MCP Server", MCP_SERVER_NAME):
			frappe.get_doc(
				{
					"doctype": "MCP Server",
					"server_name": MCP_SERVER_NAME,
					"transport_type": "http",
					"server_url": "https://mcp.example.com/mcp",
				}
			).insert(ignore_permissions=True)
		cls.addClassCleanup(
			frappe.delete_doc, "MCP Server", MCP_SERVER_NAME, force=True, ignore_permissions=True
		)

	def test_mcp_source_requires_server_in_validate(self):
		with self.assertRaises(frappe.ValidationError):
			_skill(source_type="MCP").validate()
		_skill(source_type="MCP", source_mcp_server=MCP_SERVER_NAME).validate()

	def test_mcp_source_requires_server_on_insert(self):
		with self.assertRaises(frappe.ValidationError):
			_skill(source_type="MCP", skill_name="skill-files-mcp-noserver").insert(ignore_permissions=True)
		self.assertFalse(frappe.db.exists("Skill", "skill-files-mcp-noserver"))

	def test_non_mcp_source_does_not_need_server(self):
		for source_type in ("Local", "Git", "Common Destination"):
			_skill(source_type=source_type).validate()

	def test_round_trip(self):
		name = "skill-files-roundtrip"
		self.addCleanup(frappe.delete_doc, "Skill", name, force=True, ignore_permissions=True)
		skill = _skill(
			[_file("references/api.md", "# API\n"), _file("templates/t.txt", "\u20ac")],
			skill_name=name,
			source_type="MCP",
			source_mcp_server=MCP_SERVER_NAME,
			source_digest="sha256:abc",
			discovery_mode="index",
			status="Draft",
		).insert(ignore_permissions=True)

		saved = frappe.get_doc("Skill", skill.name)
		self.assertEqual(saved.source_type, "MCP")
		self.assertEqual(saved.source_mcp_server, MCP_SERVER_NAME)
		self.assertEqual(saved.source_digest, "sha256:abc")
		self.assertEqual(saved.discovery_mode, "index")
		self.assertEqual(saved.publish_over_mcp, 0)
		self.assertEqual(
			[(f.file_path, f.size, f.content) for f in saved.skill_files],
			[("references/api.md", 6, "# API\n"), ("templates/t.txt", 3, "\u20ac")],
		)

	def test_origin_fields_are_read_only(self):
		meta = frappe.get_meta("Skill")
		for fieldname in ("source_mcp_server", "source_digest", "discovery_mode", "last_refreshed"):
			self.assertEqual(meta.get_field(fieldname).read_only, 1, fieldname)
		self.assertEqual(meta.get_field("publish_over_mcp").default, "0")
		self.assertIn("MCP", meta.get_field("source_type").options.split("\n"))
