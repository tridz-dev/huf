# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""A hostile SKILL.md must cost one skill, never the scan: alias bombs, deep nesting, huge blocks."""

import time
from unittest import mock

from frappe.tests import IntegrationTestCase

from huf.ai.skills.app_folders import scan
from huf.ai.skills.publishing.frontmatter import (
	MAX_FRONTMATTER_BYTES,
	MAX_FRONTMATTER_DEPTH,
	split_skill_md,
)
from huf.ai.skills.tests.test_app_skill_folders import PREFIX, FolderCase, write_skill

HEAD = "---\nname: {name}\ndescription: d\n"


def alias_bomb(name: str, depth: int, fan: int = 9) -> str:
	"""Nine-way aliases nested ``depth`` deep: a few hundred bytes that would expand to 9**depth items."""
	lines = ["bomb0: &bomb0 [x, x, x, x, x, x, x, x, x]"]
	for level in range(1, depth):
		refs = ",".join([f"*bomb{level - 1}"] * fan)
		lines.append(f"bomb{level}: &bomb{level} [{refs}]")
	return HEAD.format(name=name) + "\n".join(lines) + "\n---\nbody\n"


def nested(name: str, opener: str, depth: int) -> str:
	return HEAD.format(name=name) + f"x: {opener * depth}\n---\nbody\n"


class TestSafeFrontmatterLoader(IntegrationTestCase):
	def assertRefused(self, text: str, *needles: str):
		started = time.monotonic()
		with self.assertRaises(ValueError) as caught:
			split_skill_md(text)
		self.assertLess(time.monotonic() - started, 2.0, "refusal must be immediate")
		for needle in needles:
			self.assertIn(needle, str(caught.exception))

	def test_an_alias_bomb_is_refused_before_it_expands(self):
		text = alias_bomb("bomb", 40)  # 9**40 items if it were expanded
		self.assertLess(len(text), 4000)
		self.assertRefused(text, "anchor")

	def test_an_anchor_is_refused_even_without_an_alias(self):
		self.assertRefused(HEAD.format(name="a") + "x: &anchor value\n---\nb", "anchor")

	def test_a_merge_key_needs_an_alias_and_is_refused(self):
		self.assertRefused(HEAD.format(name="a") + "base: &b {k: v}\nx:\n  <<: *b\n---\nb", "anchor")

	def test_a_deeply_nested_flow_sequence_is_a_value_error_not_a_recursion_error(self):
		self.assertRefused(nested("deep", "[", 30000), "nested")

	def test_a_deeply_nested_flow_mapping_is_refused(self):
		self.assertRefused(nested("deep", "{a: ", 10000), "nested")

	def test_deep_block_nesting_is_refused(self):
		block = "\n".join("  " * i + f"k{i}:" for i in range(1, 40)) + " v"
		self.assertRefused(HEAD.format(name="deep") + "x:\n" + block + "\n---\nb", "nested")

	def test_an_oversize_block_is_refused(self):
		filler = "\n".join(f"k{i}: v" for i in range(MAX_FRONTMATTER_BYTES // 6))
		self.assertRefused(HEAD.format(name="big") + filler + "\n---\nb", "KB")

	def test_ordinary_frontmatter_still_loads(self):
		metadata, body = split_skill_md(
			HEAD.format(name="ok") + "license: MIT\nmetadata:\n  a: b\nextra:\n  - [1, 2]\n---\nbody\n"
		)
		self.assertEqual(metadata["metadata"], {"a": "b"})
		self.assertEqual(metadata["extra"], [[1, 2]])
		self.assertEqual(body, "body\n")

	def test_nesting_at_the_limit_loads(self):
		levels = MAX_FRONTMATTER_DEPTH - 1
		text = HEAD.format(name="edge") + "x: " + "[" * levels + "]" * levels + "\n---\nb"
		self.assertEqual(split_skill_md(text)[0]["name"], "edge")


class TestScanSurvivesHostileSkills(FolderCase):
	def _raw(self, name: str, text: str):
		directory = self.skills / name
		directory.mkdir(parents=True)
		(directory / "SKILL.md").write_text(text, encoding="utf-8")

	def test_the_other_skills_of_the_app_still_import(self):
		write_skill(self.skills, f"{PREFIX}-a-before")
		self._raw(f"{PREFIX}-b-bomb", alias_bomb(f"{PREFIX}-b-bomb", 40))
		self._raw(f"{PREFIX}-c-deep", nested(f"{PREFIX}-c-deep", "[", 30000))
		self._raw(f"{PREFIX}-d-braces", nested(f"{PREFIX}-d-braces", "{a: ", 10000))
		write_skill(self.skills, f"{PREFIX}-e-after")
		started = time.monotonic()
		summary = self.sync()
		self.assertLess(time.monotonic() - started, 30)
		self.assertEqual(summary["created"], 2)
		self.assertIsNotNone(self.skill(f"{PREFIX}-a-before"))
		self.assertIsNotNone(self.skill(f"{PREFIX}-e-after"))
		reasons = self.reasons(summary)
		for name in ("b-bomb", "c-deep", "d-braces"):
			self.assertIn("invalid skill", reasons[f"{PREFIX}-{name}"])
			self.assertIsNone(self.skill(f"{PREFIX}-{name}"))
		self.assertNotIn("*", reasons)  # the app itself did not fail

	def test_any_other_error_in_one_skill_is_logged_and_skipped(self):
		write_skill(self.skills, f"{PREFIX}-a-fine")
		write_skill(self.skills, f"{PREFIX}-b-boom")
		write_skill(self.skills, f"{PREFIX}-c-fine")
		real = scan._parse_bundle

		def parse(bundle):
			if bundle.name.endswith("b-boom"):
				raise RecursionError("maximum recursion depth exceeded")
			return real(bundle)

		with (
			mock.patch.object(scan, "_parse_bundle", side_effect=parse),
			mock.patch.object(scan.frappe, "log_error") as log,
		):
			summary = self.sync()
		self.assertEqual(summary["created"], 2)
		self.assertIn("RecursionError", self.reasons(summary)[f"{PREFIX}-b-boom"])
		self.assertTrue(any(f"{PREFIX}-b-boom" in str(call) for call in log.call_args_list))
		self.assertIsNotNone(self.skill(f"{PREFIX}-c-fine"))
