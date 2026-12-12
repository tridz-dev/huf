"""A provider read timeout is retried once; a second timeout surfaces."""

import asyncio
import pathlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "testing"))
import _stub_env  # noqa: E402

_stub_env.install()

from huf.ai.providers import litellm as m  # noqa: E402


def _timeout():
	return m.litellm.Timeout("read timed out", model="gemini-x", llm_provider="gemini")


class TimeoutRetryTests(unittest.TestCase):
	def test_retries_once_then_succeeds(self):
		calls = []

		def completion(**kw):
			calls.append(1)
			if len(calls) == 1:
				raise _timeout()
			return "ok"

		with patch.object(m.litellm, "completion", completion):
			self.assertEqual(asyncio.run(m._litellm_completion_with_retry(model="x")), "ok")
		self.assertEqual(len(calls), 2)

	def test_second_timeout_is_raised(self):
		calls = []

		def completion(**kw):
			calls.append(1)
			raise _timeout()

		with patch.object(m.litellm, "completion", completion):
			with self.assertRaises(m.litellm.Timeout):
				asyncio.run(m._litellm_completion_with_retry(model="x"))
		self.assertEqual(len(calls), 2)


if __name__ == "__main__":
	unittest.main()
