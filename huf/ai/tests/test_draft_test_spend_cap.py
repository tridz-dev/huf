"""The Try panel (run_agent_draft_test) honours the Agent Settings spend cap."""

import sys
import types
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.agent import agent_form_api
from huf.ai.run_budget import RunBudgetExceeded


class TestDraftTestSpendCap(unittest.TestCase):
	def _run(self, cap, estimate):
		budget = MagicMock(spec=["spend_cap_usd", "check_spend"])
		budget.spend_cap_usd = cap

		def check(cost):
			if cap and cost > cap:
				raise RunBudgetExceeded("over")

		budget.check_spend.side_effect = check
		conv_cls, execute = MagicMock(), MagicMock(return_value={})
		integration = types.SimpleNamespace(
			ConversationManager=conv_cls,
			_execute_agent_run=execute,
			_resolve_effective_model=MagicMock(return_value=("P", "M", "m")),
			_next_run_sequence=MagicMock(return_value=1),
		)
		with (
			patch.dict(sys.modules, {"huf.ai.agent.integration": integration}),
			patch.object(agent_form_api.frappe, "get_doc", return_value=MagicMock()),
			patch.object(agent_form_api, "_clean_overrides", return_value={}),
			patch.object(agent_form_api, "_validate_draft_overrides"),
			patch.object(agent_form_api, "_check_draft_rate_limit"),
			patch.object(agent_form_api, "apply_draft_overrides", return_value=MagicMock()),
			patch.object(agent_form_api.frappe, "has_permission", return_value=True),
			patch("huf.ai.draft_approvals.clean_grants", return_value=[]),
			patch("huf.ai.run_budget.RunBudget.from_agent", return_value=budget),
			patch("huf.ai.run_budget.estimate_run_cost", return_value=estimate),
		):
			try:
				agent_form_api.run_agent_draft_test("AG", "hi")
			except Exception as exc:
				return exc, conv_cls
			return None, conv_cls

	def test_over_cap_is_refused_with_a_clear_error_and_nothing_is_written(self):
		exc, conv_cls = self._run(cap=0.000001, estimate=0.01)
		self.assertIsInstance(exc, RunBudgetExceeded)
		self.assertIn("spend cap", str(exc).lower())
		conv_cls.assert_not_called()

	def test_no_cap_does_not_block(self):
		exc, conv_cls = self._run(cap=0, estimate=0.01)
		self.assertFalse(isinstance(exc, RunBudgetExceeded))
