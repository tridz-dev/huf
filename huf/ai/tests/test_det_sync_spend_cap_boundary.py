"""Boundary cases for the sync-run spend check: cap exactly equal to the estimate, zero estimate."""

import unittest

from huf.ai.run_budget import RunBudgetExceeded
from huf.ai.tests import test_run_agent_sync_spend_cap as base
from huf.ai.tests.test_run_agent_sync_spend_cap import _ReachedConversation


class TestSyncSpendCapBoundary(unittest.TestCase):
	_run = base.TestRunAgentSyncSpendCap._run

	def test_estimate_exactly_equal_to_cap_is_allowed(self):
		with self.assertRaises(_ReachedConversation):
			self._run(cap=0.5, estimate=0.5)

	def test_estimate_just_over_cap_is_refused(self):
		with self.assertRaises(RunBudgetExceeded):
			self._run(cap=0.5, estimate=0.5000001)

	def test_zero_estimate_with_cap_passes(self):
		with self.assertRaises(_ReachedConversation):
			self._run(cap=0.0001, estimate=0.0)

	def test_refused_run_estimates_exactly_once(self):
		with self.assertRaises(RunBudgetExceeded):
			self._run(cap=0.1, estimate=1)
		self.estimate.assert_called_once()


if __name__ == "__main__":
	unittest.main()
