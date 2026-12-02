"""Unit tests (no bench) for huf.ai.skills.tool_merge."""
import unittest
from types import SimpleNamespace

from huf.ai.skills.tool_merge import merge_skill_tools


def tool(name):
	return SimpleNamespace(name=name)


class TestMergeSkillTools(unittest.TestCase):
	def test_duplicate_names_are_skipped(self):
		tools = [tool("list_app_components"), tool("render_app_component")]
		merge_skill_tools(tools, [tool("render_app_component"), tool("extra")])
		self.assertEqual([t.name for t in tools], ["list_app_components", "render_app_component", "extra"])

	def test_duplicates_inside_skill_tools_collapse(self):
		tools = []
		merge_skill_tools(tools, [tool("a"), tool("a"), tool("b")])
		self.assertEqual([t.name for t in tools], ["a", "b"])

	def test_names_are_unique_after_merge(self):
		tools = [tool("x")]
		merge_skill_tools(tools, [tool("x"), tool("y"), tool("y")])
		names = [t.name for t in tools]
		self.assertEqual(len(names), len(set(names)))
