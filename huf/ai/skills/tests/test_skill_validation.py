# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

import datetime
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from frappe.tests import IntegrationTestCase

from huf.ai.skills import validation
from huf.ai.skills.builtin_knowledge import SKILL_NAME, get_knowledge_skill_manifest
from huf.ai.skills.importer import SkillImportError, _extract_huf_archive, _parse_skill_manifest
from huf.ai.skills.validation import scan_skill_tree, validate_frontmatter


def _fm(**over):
	data = {"name": "my-skill", "description": "Does things."}
	data.update(over)
	return data


class TestFrontmatterValidation(IntegrationTestCase):
	def test_valid(self):
		data, warnings = validate_frontmatter(_fm(metadata={"a": "b"}), "my-skill")
		self.assertEqual(data["name"], "my-skill")
		self.assertEqual(warnings, [])

	def test_invalid_names_rejected(self):
		for bad in (
			"Upper", "-lead", "trail-", "dou--ble", "sp ace", "a" * 65, "", 5, None,
			"x\n", "my-skill\n", "a\nb",  # a trailing newline is not part of a valid name
		):  # fmt: skip
			with self.assertRaises(SkillImportError, msg=repr(bad)):
				validate_frontmatter(_fm(name=bad))

	def test_name_max_length_ok(self):
		validate_frontmatter(_fm(name="a" * 64))

	def test_underscore_normalized_with_warning(self):
		data, warnings = validate_frontmatter(_fm(name="old_style_skill"), "old_style_skill")
		self.assertEqual(data["name"], "old-style-skill")
		self.assertEqual(len(warnings), 1)

	def test_folder_mismatch_warns_only(self):
		data, warnings = validate_frontmatter(_fm(), "other-folder")
		self.assertEqual(data["name"], "my-skill")
		self.assertEqual(len(warnings), 1)

	def test_description_rules(self):
		for bad in (None, "", "   ", 3):
			with self.assertRaises(SkillImportError):
				validate_frontmatter(_fm(description=bad))
		validate_frontmatter(_fm(description="x" * 1024))
		with self.assertRaises(SkillImportError):
			validate_frontmatter(_fm(description="x" * 1025))

	def test_metadata_values_must_be_strings(self):
		for bad in ({"a": 1}, {"a": ["x"]}, ["x"], "x"):
			with self.assertRaises(SkillImportError):
				validate_frontmatter(_fm(metadata=bad))

	def test_non_json_serializable_rejected(self):
		with self.assertRaises(SkillImportError):
			validate_frontmatter(_fm(released=datetime.date(2026, 1, 1)))


class TestParseAndBuiltin(IntegrationTestCase):
	def test_parse_manifest_carries_warnings(self):
		root = Path(tempfile.mkdtemp())
		try:
			skill = root / "folder-a"
			skill.mkdir()
			(skill / "SKILL.md").write_text("---\nname: snake_case\ndescription: d\n---\nBody\n")
			manifest = _parse_skill_manifest(str(skill))
			self.assertEqual(manifest["name"], "snake-case")
			self.assertEqual(len(manifest["_import_warnings"]), 2)
		finally:
			shutil.rmtree(root)

	def test_builtin_skill_keeps_its_record_name(self):
		self.assertEqual(get_knowledge_skill_manifest()["name"], SKILL_NAME)


class TestSkillTreeScan(IntegrationTestCase):
	def setUp(self):
		self.root = Path(tempfile.mkdtemp())

	def tearDown(self):
		shutil.rmtree(self.root, ignore_errors=True)

	def test_skips_hidden_and_symlinks(self):
		(self.root / "SKILL.md").write_text("x")
		(self.root / ".secret").write_text("x")
		(self.root / ".git").mkdir()
		(self.root / ".git" / "config").write_text("x")
		(self.root / "ref").mkdir()
		(self.root / "ref" / "a.md").write_text("x")
		os.symlink("/etc/hostname", self.root / "link.txt")
		os.symlink("/etc", self.root / "linkdir")
		names = sorted(p.relative_to(self.root).as_posix() for p in scan_skill_tree(self.root))
		self.assertEqual(names, ["SKILL.md", "ref/a.md"])

	def test_symlinked_skill_md_rejected(self):
		os.symlink("/etc/hostname", self.root / "SKILL.md")
		with self.assertRaises(SkillImportError):
			scan_skill_tree(self.root)

	def test_file_count_cap(self):
		for i in range(validation.MAX_SKILL_FILES + 1):
			(self.root / f"f{i}.txt").write_text("")
		with self.assertRaises(SkillImportError):
			scan_skill_tree(self.root)

	def test_file_count_at_cap_ok(self):
		for i in range(validation.MAX_SKILL_FILES):
			(self.root / f"f{i}.txt").write_text("")
		self.assertEqual(len(scan_skill_tree(self.root)), validation.MAX_SKILL_FILES)

	def test_size_cap(self):
		with open(self.root / "big.bin", "wb") as f:
			f.truncate(validation.MAX_SKILL_BYTES + 1)
		with self.assertRaises(SkillImportError):
			scan_skill_tree(self.root)

	def test_zip_over_file_cap_rejected(self):
		archive = self.root / "s.huf"
		with zipfile.ZipFile(archive, "w") as zf:
			zf.writestr("SKILL.md", "---\nname: a\ndescription: d\n---\n")
			for i in range(validation.MAX_SKILL_FILES):
				zf.writestr(f"f{i}.txt", "")
		out = self.root / "out"
		out.mkdir()
		with self.assertRaises(SkillImportError):
			_extract_huf_archive(str(archive), str(out))
