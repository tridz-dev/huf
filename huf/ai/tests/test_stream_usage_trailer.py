"""C4: streamed tool rounds must keep the usage that arrives after finish_reason."""

import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from huf.ai.providers.stream_usage import chunk_usage, drain_trailing_usage  # noqa: E402


def _fake_stream():
	yield NS(choices=[NS(delta=NS(content=None), finish_reason=None)], usage=None)
	yield NS(choices=[NS(delta=NS(content=None), finish_reason="tool_calls")], usage=None)
	yield NS(choices=[], usage={"prompt_tokens": 4625, "completion_tokens": 120})  # trailer


class TestTrailer(unittest.TestCase):
	def test_loop_that_breaks_at_finish_loses_usage_without_drain(self):
		stream = _fake_stream()
		usage = None
		for chunk in stream:
			usage = chunk_usage(chunk) or usage
			if chunk.choices and chunk.choices[0].finish_reason:
				break
		self.assertIsNone(usage)

	def test_drain_after_finish_recovers_usage(self):
		stream = _fake_stream()
		usage = None
		for chunk in stream:
			usage = chunk_usage(chunk) or usage
			if chunk.choices and chunk.choices[0].finish_reason:
				usage = drain_trailing_usage(stream, usage)
				break
		self.assertEqual(usage["prompt_tokens"], 4625)

	def test_dict_chunks_and_broken_stream(self):
		def broken():
			yield {"usage": {"prompt_tokens": 1}}
			raise RuntimeError("boom")

		self.assertEqual(drain_trailing_usage(broken())["prompt_tokens"], 1)
		self.assertEqual(drain_trailing_usage(iter([]), {"x": 1}), {"x": 1})
