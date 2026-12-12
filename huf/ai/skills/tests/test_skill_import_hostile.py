# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Untrusted SKILL.md text on every import path: alias bombs, deep nesting, oversize, and the
``---`` splitting rule. One hostile skill must cost that skill, never the rest of the import."""

import io
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.mcp_support import resources
from huf.ai.skills import importer
from huf.ai.skills.importer import SkillImportError, _parse_frontmatter, _parse_skill_manifest
from huf.ai.skills.mcp_skills import source as mcp_source
from huf.ai.skills.publishing import frontmatter as publishing_frontmatter
from huf.ai.skills.tests.test_mcp_skill_import import (
	SERVER,
	FakeServer,
	McpSkillTestCase,
	_digest,
	_skill,
)
from huf.ai.skills.tests.test_app_skill_folders import PREFIX, FolderCase, write_skill
from huf.ai.skills.tests.test_skill_hostile_frontmatter import HEAD, alias_bomb, nested

REPO = "https://github.com/example/skills"
GOOD_A, BOMB, GOOD_C = "f5-aaa-ok", "f5-bbb-bomb", "f5-ccc-ok"
ALL = (GOOD_A, BOMB, GOOD_C, "f5-hr", "f5-crlf", "f5-only", "f5-mcp-bomb", "h3-docs")
FAST = 3.0


def bomb_text(name: str) -> str:
	"""The ten-way bomb of the review (a few hundred bytes): six levels, 10**6 items if it were expanded."""
	text = alias_bomb(name, 6, fan=10)
	assert len(text) < 600
	return text


def _write(root: Path, name: str, text: str) -> Path:
	directory = root / name
	directory.mkdir(parents=True, exist_ok=True)
	(directory / "SKILL.md").write_bytes(text.encode("utf-8"))
	return directory


def _good(name: str) -> str:
	return f"---\nname: {name}\ndescription: A fine skill.\n---\n\nDo the thing.\n"


def _delete(names):
	for skill_name in names:
		found = frappe.db.get_value("Skill", {"skill_name": skill_name}, "name")
		if found:
			frappe.delete_doc("Skill", found, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: test fixtures must survive the importer's own rollback


class TestParserRefusesHostileText(IntegrationTestCase):
	def assertQuickRefusal(self, text, *needles):
		started = time.monotonic()
		with self.assertRaises(SkillImportError) as caught:
			_parse_frontmatter(text)
		self.assertLess(time.monotonic() - started, FAST)
		for needle in needles:
			self.assertIn(needle, str(caught.exception))

	def test_alias_bomb(self):
		self.assertQuickRefusal(bomb_text("bomb"), "anchor")

	def test_the_bomb_grows_without_the_ban(self):
		"""Why the ban matters: the same text expands past a megabyte once serialised."""
		import json

		import yaml

		block = bomb_text("x").split("---\n")[1]
		self.assertGreater(len(json.dumps(yaml.safe_load(block))), 1_000_000)

	def test_deep_nesting(self):
		self.assertQuickRefusal(nested("deep", "[", 30000), "nested")
		self.assertQuickRefusal(nested("deep", "{a: ", 10000), "nested")

	def test_oversize_block(self):
		filler = "\n".join(f"k{i}: v" for i in range(publishing_frontmatter.MAX_FRONTMATTER_BYTES // 6))
		self.assertQuickRefusal(HEAD.format(name="big") + filler + "\n---\nb", "KB")

	def test_serialised_size_is_capped_as_well(self):
		text = HEAD.format(name="wide") + "x: " + "a" * 200 + "\n---\nb"
		with mock.patch.object(publishing_frontmatter, "MAX_FRONTMATTER_SERIALISED", 100):
			self.assertQuickRefusal(text, "too large")
		self.assertEqual(_parse_frontmatter(text)[0]["name"], "wide")

	def test_a_recursion_error_is_a_skill_import_error(self):
		with mock.patch.object(publishing_frontmatter.yaml, "load", side_effect=RecursionError):
			self.assertQuickRefusal(_good("a"), "nested")

	def test_ordinary_frontmatter_parses(self):
		data, body = _parse_frontmatter(
			HEAD.format(name="ok") + "license: MIT\nmetadata:\n  a: b\n---\n\nbody\n"
		)
		self.assertEqual(data["metadata"], {"a": "b"})
		self.assertEqual(body, "body")


class TestSplitRule(IntegrationTestCase):
	"""Only the leading block (first line ``---`` up to the next line that is exactly ``---``)."""

	def setUp(self):
		self.tmp = Path(tempfile.mkdtemp(prefix="huf_f5_split_"))

	def tearDown(self):
		shutil.rmtree(self.tmp, ignore_errors=True)

	def test_horizontal_rules_in_the_body_stay_in_the_body(self):
		text = "---\nname: f5-hr\ndescription: Use for A\n---\n\n# T\n\nOne\n\n---\n\nTwo\n\n---\n\nThree\n"
		manifest = _parse_skill_manifest(str(_write(self.tmp, "f5-hr", text)))
		self.assertEqual(manifest["description"], "Use for A")
		self.assertEqual(manifest["instructions"], "# T\n\nOne\n\n---\n\nTwo\n\n---\n\nThree")

	def test_dashes_inside_a_frontmatter_value_are_not_a_fence(self):
		text = "---\nname: x\ndescription: Use for A --- B splits\n---\nbody\n"
		data, body = _parse_frontmatter(text)
		self.assertEqual(data["description"], "Use for A --- B splits")
		self.assertEqual(body, "body")

	def test_crlf_file(self):
		text = "---\r\nname: f5-crlf\r\ndescription: Windows\r\n---\r\n\r\nLine one\r\n\r\n---\r\n\r\nLine two\r\n"
		manifest = _parse_skill_manifest(str(_write(self.tmp, "f5-crlf", text)))
		self.assertEqual(manifest["description"], "Windows")
		self.assertIn("---", manifest["instructions"])
		self.assertTrue(manifest["instructions"].startswith("Line one"))
		self.assertTrue(manifest["instructions"].endswith("Line two"))

	def test_frontmatter_only(self):
		for text in ("---\nname: f5-only\ndescription: Only\n---\n", "---\nname: f5-only\ndescription: Only\n---"):
			manifest = _parse_skill_manifest(str(_write(self.tmp, "f5-only", text)))
			self.assertEqual(manifest["instructions"], "")
			self.assertEqual(manifest["description"], "Only")

	def test_no_closing_fence_is_not_frontmatter(self):
		self.assertIsNone(_parse_frontmatter("---\nname: x\ndescription: d\nbody"))
		self.assertIsNone(_parse_frontmatter("no frontmatter\n---\nname: x\n---\n"))
		self.assertIsNone(_parse_frontmatter("---\n\n---\nbody"))


class TestGitAndHufImports(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.tmp = Path(tempfile.mkdtemp(prefix="huf_f5_import_"))
		_delete(ALL)

	def tearDown(self):
		frappe.set_user("Administrator")
		_delete(ALL)
		shutil.rmtree(self.tmp, ignore_errors=True)

	def _git(self, hostile: str):
		def clone(repo_url, target_dir, ref="main"):
			root = Path(target_dir) / "skills"
			_write(root, GOOD_A, _good(GOOD_A))
			_write(root, BOMB, hostile)
			_write(root, GOOD_C, _good(GOOD_C))

		started = time.monotonic()
		with mock.patch.object(importer, "_run_git_clone", side_effect=clone):
			result = importer.import_skill_from_git(REPO)
		self.assertLess(time.monotonic() - started, 10)
		return result

	def test_git_import_survives_a_bomb(self):
		result = self._git(bomb_text(BOMB))
		self.assertEqual(sorted(r["skill"] for r in result["imported"]), [GOOD_A, GOOD_C])
		self.assertEqual(len(result["errors"]), 1)
		self.assertIn(BOMB, result["errors"][0])
		self.assertIn("anchor", result["errors"][0])
		self.assertIsNone(frappe.db.get_value("Skill", {"skill_name": BOMB}))

	def test_git_import_survives_deep_nesting_and_oversize(self):
		for hostile in (
			nested(BOMB, "[", 30000),
			HEAD.format(name=BOMB) + "x: " + "a" * 70000 + "\n---\nbody\n",
		):
			result = self._git(hostile)
			self.assertEqual(sorted(r["skill"] for r in result["imported"]), [GOOD_A, GOOD_C])
			self.assertEqual(len(result["errors"]), 1)
			self.assertIsNone(frappe.db.get_value("Skill", {"skill_name": BOMB}))
			_delete((GOOD_A, GOOD_C))

	def test_a_single_skill_repository_with_a_bomb_reports_an_error(self):
		def clone(repo_url, target_dir, ref="main"):
			_write(Path(target_dir), "skills", "")  # placeholder directory
			(Path(target_dir) / "skills" / "SKILL.md").write_text(bomb_text("skills"), encoding="utf-8")

		with mock.patch.object(importer, "_run_git_clone", side_effect=clone):
			result = importer.import_skill_from_git(REPO)
		self.assertEqual(result["imported"], [])
		self.assertEqual(len(result["errors"]), 1)

	def _huf_file(self, files: dict[str, str]):
		buffer = io.BytesIO()
		with zipfile.ZipFile(buffer, "w") as archive:
			for rel, text in files.items():
				archive.writestr(rel, text)
		file_doc = frappe.get_doc(
			{"doctype": "File", "file_name": "f5-hostile.huf", "content": buffer.getvalue(), "is_private": 1}
		).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("File", file_doc.name, force=True, ignore_permissions=True))
		return file_doc.file_url

	def test_huf_import_refuses_a_bomb(self):
		url = self._huf_file({"SKILL.md": bomb_text(BOMB)})
		started = time.monotonic()
		with self.assertRaises(SkillImportError):
			importer.import_skill_from_huf(url)
		self.assertLess(time.monotonic() - started, FAST)
		self.assertIsNone(frappe.db.get_value("Skill", {"skill_name": BOMB}))

	def test_huf_import_keeps_a_body_with_rules(self):
		text = "---\nname: f5-hr\ndescription: Rules\n---\n\nA\n\n---\n\nB\n"
		result = importer.import_skill_from_huf(self._huf_file({"SKILL.md": text}))
		doc = frappe.get_doc("Skill", frappe.db.get_value("Skill", {"skill_name": result["skill"]}))
		self.assertEqual(doc.instructions, "A\n\n---\n\nB")

	def test_builtin_style_manifest_parse_is_unchanged(self):
		directory = _write(self.tmp, GOOD_A, _good(GOOD_A))
		self.assertEqual(_parse_skill_manifest(str(directory))["instructions"], "Do the thing.")


class HostileFake(FakeServer):
	"""Serves a bomb as SKILL.md whose listing carries an honest, tiny frontmatter object."""

	def entry(self):
		entry = super().entry()
		if self.frontmatter is False:
			entry.frontmatter = {"name": self.name, "description": "Docs skill."}
		return entry


class TestMcpImportAndRefreshSurviveABomb(McpSkillTestCase):
	extra_skill_names = (*McpSkillTestCase.extra_skill_names, "f5-mcp-bomb")

	def _bomb(self, name="h3-docs"):
		return HostileFake(name=name, skill_md=bomb_text(name), frontmatter=False, files={})

	def test_import_refuses_a_bomb_in_the_sep2640_shape(self):
		fake = self._bomb()
		started = time.monotonic()
		with fake.patch(), self.assertRaisesRegex(SkillImportError, "anchor"):
			mcp_source.import_mcp_skill(SERVER, fake.uri)
		self.assertLess(time.monotonic() - started, FAST)
		self.assertIsNone(_skill("h3-docs"))

	def test_import_refuses_a_bomb_in_the_legacy_shape(self):
		fake = self._bomb()
		fake.mode = "legacy"
		started = time.monotonic()
		with fake.patch(), self.assertRaisesRegex(SkillImportError, "anchor"):
			mcp_source.import_mcp_skill(SERVER, fake.uri)
		self.assertLess(time.monotonic() - started, FAST)
		self.assertIsNone(_skill("h3-docs"))

	def test_refresh_refuses_a_bomb_and_keeps_the_stored_skill(self):
		good = FakeServer()
		self.import_it(good)
		before = _skill("h3-docs")
		hostile = self._bomb()
		started = time.monotonic()
		with hostile.patch(), self.assertRaises(SkillImportError):
			mcp_source.refresh_mcp_skill(before.name, apply=1)
		self.assertLess(time.monotonic() - started, FAST)
		after = _skill("h3-docs")
		self.assertEqual((after.instructions, after.source_digest), (before.instructions, before.source_digest))

	def test_a_body_with_rules_imports_whole(self):
		body = "# Docs\n\nOne\n\n---\n\nTwo\n"
		fake = FakeServer(
			skill_md=f"---\nname: h3-docs\ndescription: Docs skill.\n---\n\n{body}", frontmatter=True
		)
		self.import_it(fake)
		self.assertEqual(_skill("h3-docs").instructions, body.strip())
		self.assertTrue(_digest(fake.skill_md))


class TestFolderScanSurvivesTheReviewBomb(FolderCase):
	def test_the_other_skills_of_the_app_still_import(self):
		write_skill(self.skills, f"{PREFIX}-a-before")
		_write(self.skills, f"{PREFIX}-b-bomb", bomb_text(f"{PREFIX}-b-bomb"))
		write_skill(self.skills, f"{PREFIX}-c-after")
		started = time.monotonic()
		summary = self.sync()
		self.assertLess(time.monotonic() - started, 30)
		self.assertEqual(summary["created"], 2)
		self.assertIn("anchor", self.reasons(summary)[f"{PREFIX}-b-bomb"])
		self.assertIsNone(self.skill(f"{PREFIX}-b-bomb"))
