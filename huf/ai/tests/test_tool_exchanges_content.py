"""Tool results that are not plain strings (lists or dicts) must still produce exchange candidates.

A missing json import once raised a NameError here that the function's broad except swallowed, which
silently turned Context Relevance compaction off for the whole conversation."""

import unittest
from unittest.mock import patch

from huf.ai.conversation.tool_exchanges import get_tool_exchange_candidates


def _history(content):
	call = {"id": "call_0", "type": "function", "function": {"name": "tool_a", "arguments": "{}"}}
	return [
		{"role": "user", "content": "hi"},
		{"role": "assistant", "content": None, "tool_calls": [call]},
		{"role": "tool", "tool_call_id": "call_0", "content": content},
	]


class TestToolExchangesNonStringContent(unittest.TestCase):
	def _candidates(self, content):
		with patch("huf.ai.conversation.tool_exchanges.frappe.get_all", return_value=[]):
			return get_tool_exchange_candidates("CONV-X", _history(content))

	def test_list_content_produces_a_candidate_with_a_summary(self):
		candidates = self._candidates([{"type": "text", "text": "price is 12"}])
		self.assertEqual(len(candidates), 1)
		self.assertIn("price is 12", candidates[0]["summary"])

	def test_dict_content_produces_a_candidate(self):
		candidates = self._candidates({"ok": True})
		self.assertEqual(len(candidates), 1)
		self.assertIn("ok", candidates[0]["summary"])

	def test_string_content_unchanged(self):
		self.assertEqual(len(self._candidates("done")), 1)
