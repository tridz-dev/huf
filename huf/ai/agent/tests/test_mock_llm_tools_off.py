"""Mock LLM drops scripted tool calls when the request offers no tools (T-302 e).

Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_mock_llm_tools_off
"""
import asyncio
import unittest

from huf.testing.chat_e2e import mock_llm


def _msgs(marker):
	return [{"role": "user", "content": f"{marker} add 2 3 4"}]


class TestMockToolsOff(unittest.TestCase):
	def _run(self, **kw):
		return asyncio.run(mock_llm._mock_completion(model="m", **kw))

	def test_tools_present_returns_tool_calls(self):
		r = self._run(messages=_msgs("[[scenario:tool_single]]"), tools=[{"type": "function", "function": {"name": "x"}}])
		self.assertTrue(r.choices[0].message.tool_calls)

	def test_no_tools_drops_calls_and_returns_final_text(self):
		for kw in ({}, {"tools": []}, {"tools": None}):
			r = self._run(messages=_msgs("[[scenario:tool_single]]"), **kw)
			msg = r.choices[0].message
			self.assertFalse(msg.tool_calls)
			self.assertEqual(r.choices[0].finish_reason, "stop")
			self.assertEqual(msg.content, "I added the numbers with the tool. The total is 9.")

	def test_stream_no_tools(self):
		async def go():
			gen = await mock_llm._mock_completion(model="m", messages=_msgs("[[scenario:tool_single]]"), stream=True)
			return list(gen)

		chunks = asyncio.run(go())
		self.assertFalse(any(getattr(c.choices[0].delta, "tool_calls", None) for c in chunks if c.choices))
		self.assertIn("I added the numbers with the tool. The total is 9.", "".join((c.choices[0].delta.content or "") for c in chunks if c.choices))
