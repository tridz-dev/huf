"""The queued/sync run path must enforce Agent Settings spend_cap_usd before writing anything (only streaming did)."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.agent import integration
from huf.ai.run_budget import RunBudget, RunBudgetExceeded


def _agent():
	return frappe._dict(
		name="A1", disabled=0, allow_guest=0, persist_conversation=1, model="m", provider="p", max_turns=5
	)


class _ReachedConversation(Exception):
	"""Sentinel: the run got past the spend check and reached conversation creation."""


class TestRunAgentSyncSpendCap(unittest.TestCase):
	def _run(self, cap, estimate):
		budget = RunBudget(deadline_at=None, max_turns_ceiling=5, depth=0, ancestry=[], spend_cap_usd=cap)
		conv_cls = MagicMock(side_effect=_ReachedConversation())
		self.estimate = MagicMock(return_value=estimate)
		with (
			patch.object(integration.frappe, "get_doc", return_value=_agent()),
			patch.object(integration, "resolve_run_identity_and_authorize", return_value=SimpleNamespace(authorized=True)),
			patch.object(integration, "_resolve_effective_model", return_value=("p", "m", "m")),
			patch.object(integration.RunBudget, "from_agent", return_value=budget),
			patch.object(integration, "estimate_run_cost", self.estimate),
			patch.object(integration, "ConversationManager", conv_cls),
		):
			return integration.run_agent_sync(agent_name="A1", prompt="hi")

	def test_estimate_over_cap_is_refused_before_any_write(self):
		with self.assertRaises(RunBudgetExceeded):
			self._run(cap=0.0001, estimate=0.5)
		self.estimate.assert_called_once()

	def test_no_cap_does_not_block(self):
		with self.assertRaises(_ReachedConversation):
			self._run(cap=0, estimate=0.5)
		self.estimate.assert_not_called()

	def test_estimate_under_cap_passes_the_check(self):
		with self.assertRaises(_ReachedConversation):
			self._run(cap=10, estimate=0.5)
		self.estimate.assert_called_once()
