"""run_stream, when every round asks for another tool, stops at the ceiling-capped turn count,
reports the max-turns error (not the empty-response one) and carries the rounds' usage and cost."""

import itertools
import unittest
from unittest.mock import patch

from huf.ai.cost_calculator import CostResult
from huf.ai.providers.litellm import run_stream
from huf.ai.run_budget import MAX_TURNS_ERROR
from huf.ai.tests.test_litellm_public_error_chunks import TestPublicErrorChunks, _tool_chunks


class TestMaxTurnsStream(unittest.TestCase):
	_run = TestPublicErrorChunks._run

	def _exhaust(self, ceiling, agent_turns=20):
		calls = []
		counter = itertools.count()

		async def always_tools(**kw):
			calls.append(kw)
			chunks = _tool_chunks()
			# a different call each round so the repeated-call loop guard does not trip first
			chunks[0].choices[0].delta.tool_calls[0].function.arguments = '{"n": %d}' % next(counter)
			return chunks

		with (
			patch("huf.ai.providers.litellm.effective_max_turns", side_effect=lambda v: min(v or 20, ceiling)),
			patch("huf.ai.cost_calculator.calculate_cost_detailed", return_value=CostResult(cost=0.001, source="test")),
		):
			chunks = self._run(always_tools)
		return chunks, calls

	def test_exhaustion_reports_max_turns_with_usage_and_cost(self):
		chunks, calls = self._exhaust(ceiling=2)
		self.assertEqual(len(calls), 2)  # capped by the ceiling, not agent.max_turns=20
		errors = [c for c in chunks if c.get("type") == "error"]
		self.assertEqual(len(errors), 1, chunks)
		err = errors[0]
		self.assertEqual(err["error_kind"], "max_turns")
		self.assertEqual(err["error"], MAX_TURNS_ERROR)
		self.assertEqual(err["usage"]["input_tokens"], 2)  # 1 per round, summed
		self.assertEqual(err["usage"]["round_count"], 2)
		self.assertAlmostEqual(err["cost"], 0.002)
		self.assertFalse([c for c in chunks if c.get("type") == "complete"])


if __name__ == "__main__":
	unittest.main()
