"""Tests for scripts/check_app_skills.py. Run: python3 -B -m pytest scripts/tests/test_check_app_skills.py"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_app_skills as checker


def skill_md(name="demo", extra="", description="A demo skill."):
	return f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n# Demo\n"


class CheckAppSkillsTests(unittest.TestCase):
	def setUp(self):
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		self.skills = Path(tmp.name) / "skills"
		self.skill = self.skills / "demo"
		(self.skill / "references").mkdir(parents=True)
		(self.skill / "SKILL.md").write_text(skill_md(), encoding="utf-8")
		(self.skill / "references" / "a.md").write_text("a", encoding="utf-8")

	def run_checker(self):
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			code = checker.main(["check_app_skills.py", str(self.skills)])
		return code, out.getvalue()

	def assert_fails(self, needle):
		code, output = self.run_checker()
		self.assertEqual(code, 1, output)
		self.assertIn(needle, output)

	def write_skill_md(self, **kwargs):
		(self.skill / "SKILL.md").write_text(skill_md(**kwargs), encoding="utf-8")

	def test_valid_bundle_passes(self):
		code, output = self.run_checker()
		self.assertEqual(code, 0, output)

	def test_frontmatter_rules(self):
		cases = {
			"invalid skill name": {"name": "Bad_Name"},
			"must match its directory": {"name": "other"},
			"description must contain 1 to 1024": {"description": '""'},
			"description must contain 1 to 1024 characters": {"description": "x" * 1025},
			"compatibility must contain 1 to 500": {"extra": f"compatibility: {'c' * 501}\n"},
			"metadata must map strings to strings": {"extra": "metadata:\n  count: 3\n"},
			"license must be a string": {"extra": "license: 3\n"},
		}
		for needle, kwargs in cases.items():
			with self.subTest(needle):
				self.write_skill_md(**kwargs)
				self.assert_fails(needle)

	def test_missing_frontmatter_fails(self):
		(self.skill / "SKILL.md").write_text("# no frontmatter\n", encoding="utf-8")
		self.assert_fails("requires YAML frontmatter")

	def test_symlink_fails(self):
		os.symlink("../SKILL.md", self.skill / "references" / "link.md")
		self.assert_fails("symlinks are not allowed")

	def test_hidden_file_fails(self):
		(self.skill / "references" / ".hidden").write_text("x", encoding="utf-8")
		self.assert_fails("hidden files are not allowed")

	def test_bytecode_fails(self):
		(self.skill / "__pycache__").mkdir()
		(self.skill / "__pycache__" / "x.pyc").write_bytes(b"x")
		self.assert_fails("bytecode caches are not allowed")

	def test_dangling_symlink_is_a_readable_error(self):
		os.symlink("missing-target.md", self.skill / "references" / "dangle.md")
		code, output = self.run_checker()
		self.assertEqual(code, 1, output)
		self.assertIn("references/dangle.md: symlinks are not allowed", output)
		self.assertNotIn("Traceback", output)

	def test_513_files_fail(self):
		for index in range(513 - 2):
			(self.skill / "references" / f"gen{index:03d}.md").write_text("x", encoding="utf-8")
		self.assert_fails("limit is 512")

	def test_nested_skill_with_matching_name_passes(self):
		nested = self.skills / "group" / "inner"
		nested.mkdir(parents=True)
		(nested / "SKILL.md").write_text(skill_md(name="inner"), encoding="utf-8")
		code, output = self.run_checker()
		self.assertEqual(code, 0, output)
		self.assertIn("2 skill(s)", output)

	def test_nested_skill_with_wrong_name_fails(self):
		nested = self.skills / "group" / "inner"
		nested.mkdir(parents=True)
		(nested / "SKILL.md").write_text(skill_md(name="group"), encoding="utf-8")
		self.assert_fails("group/inner/SKILL.md: skill name must match its directory")

	def test_skill_md_directly_under_skills_fails(self):
		(self.skills / "SKILL.md").write_text(skill_md(name="skills"), encoding="utf-8")
		self.assert_fails("must sit inside a skill directory")

	def test_real_bundle_passes(self):
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			code = checker.main(["check_app_skills.py"])
		self.assertEqual(code, 0, out.getvalue())


if __name__ == "__main__":
	unittest.main()
