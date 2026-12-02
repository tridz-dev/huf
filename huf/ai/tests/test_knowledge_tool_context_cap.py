"""Knowledge search results must not be cut to the generic tool cap (Track-Item: STUB-E2E)."""

import unittest
from types import SimpleNamespace

from huf.ai.providers.litellm import _context_cap_for_tool, _truncate_tool_result_for_context


class TestKnowledgeToolContextCap(unittest.TestCase):
	def test_knowledge_tool_uses_knowledge_budget(self):
		agent = SimpleNamespace(max_knowledge_tokens=4000)
		self.assertEqual(_context_cap_for_tool(agent, "knowledge_search_tool", 2000), 16000)

	def test_other_tools_keep_generic_cap(self):
		agent = SimpleNamespace(max_knowledge_tokens=4000)
		self.assertEqual(_context_cap_for_tool(agent, "frappe_get_record", 2000), 2000)

	def test_cap_never_drops_below_generic(self):
		agent = SimpleNamespace(max_knowledge_tokens=10)
		self.assertEqual(_context_cap_for_tool(agent, "knowledge_search_tool", 2000), 2000)
		self.assertEqual(_context_cap_for_tool(None, "knowledge_search_tool", 2000), 2000)

	def test_five_results_survive_in_context(self):
		text = "\n".join(f"## Result {i}\n" + "x" * 1500 for i in range(1, 6))
		cap = _context_cap_for_tool(SimpleNamespace(max_knowledge_tokens=4000), "knowledge_search_tool", 2000)
		kept = _truncate_tool_result_for_context(text, cap)
		self.assertIn("## Result 5", kept)
		self.assertNotIn("## Result 5", _truncate_tool_result_for_context(text, 2000))
