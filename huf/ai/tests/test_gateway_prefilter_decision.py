"""Unit tests for the Gateway Decision Runtime pre-filter (T12.01, PLAN.md §3.10
"Gateways (pre-filter, PR 12)").

Frappe-free: ``huf.ai.gateway_core.pre_filter.frappe`` is patched and
``huf.ai.decision.service.run_policy`` is patched at its defining module (the
function imports ``service`` locally). "Continue" means ``None`` is returned.

Run with:
    bench --site $SITE run-tests --app huf --module huf.ai.tests.test_gateway_prefilter_decision
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.gateway_core import pre_filter
from huf.ai.decision.types import (
	CandidateSource,
	DecisionAnswer,
	DecisionResponse,
	DecisionStatus,
	QuestionKind,
	ServiceResult,
)


def gateway(**overrides):
	values = {
		"name": "Support Telegram",
		"provider": "Telegram",
		"is_enabled": 1,
		"execution_user": "gateway-bot",
		"pre_filter_policy": "",
		"pre_filter_mode": "Off",
		"pre_filter_no_agent_reply": "",
	}
	values.update(overrides)
	return SimpleNamespace(**values)


def queued_agent_event(**overrides):
	values = dict(
		name="GATEWAY-EVENT-PF01",
		status="Queued",
		gateway="Support Telegram",
		target_type="Agent",
		target_agent="Support Agent",
		message_text="hello",
		thread_id="123",
		conversation_id="2000000001",
		sender_id="42",
	)
	values.update(overrides)
	return MagicMock(**values)


def success_result(value, *, decision_call="DC-001"):
	return ServiceResult(
		status=DecisionStatus.SUCCESS,
		response=DecisionResponse(
			status=DecisionStatus.SUCCESS,
			answers={"classification": DecisionAnswer("classification", QuestionKind.SELECT, value)},
		),
		decision_call=decision_call,
	)


PATCH_FRAPPE = "huf.ai.gateway_core.pre_filter.frappe"
RUN_POLICY = "huf.ai.decision.service.run_policy"


class TestPreFilterOffOrUnconfigured(unittest.TestCase):
	def test_off_mode_never_calls_run_policy(self):
		with patch(RUN_POLICY) as run_policy:
			result = pre_filter.run_gateway_pre_filter(
				gateway(pre_filter_mode="Off", pre_filter_policy="pf-policy"), queued_agent_event()
			)
		run_policy.assert_not_called()
		self.assertIsNone(result)

	def test_enforce_mode_with_no_policy_never_calls_run_policy(self):
		with patch(RUN_POLICY) as run_policy:
			result = pre_filter.run_gateway_pre_filter(
				gateway(pre_filter_mode="Enforce", pre_filter_policy=""), queued_agent_event()
			)
		run_policy.assert_not_called()
		self.assertIsNone(result)

	def test_bare_namespace_gateway_without_fields_is_unconfigured(self):
		with patch(RUN_POLICY) as run_policy:
			result = pre_filter.run_gateway_pre_filter(SimpleNamespace(name="g"), queued_agent_event())
		run_policy.assert_not_called()
		self.assertIsNone(result)


class TestPreFilterEnforceSpam(unittest.TestCase):
	def test_spam_answer_rejects_event_with_audit(self):
		event = queued_agent_event()
		configured = gateway(pre_filter_mode="Enforce", pre_filter_policy="pf-policy")
		with patch(RUN_POLICY, return_value=success_result("spam")) as run_policy:
			result = pre_filter.run_gateway_pre_filter(configured, event)

		self.assertEqual(result, {"event_name": event.name, "status": "Rejected"})
		rejection = event.db_set.call_args.args[0]
		self.assertEqual(rejection["status"], "Rejected")
		self.assertIn("spam", rejection["error_message"])
		self.assertIn("DC-001", rejection["error_message"])

		call_kwargs = run_policy.call_args.kwargs
		self.assertEqual(call_kwargs["mode"], "Enforce")
		self.assertEqual(call_kwargs["surface"], "gateway")
		self.assertEqual(call_kwargs["candidate_source"], CandidateSource.POLICY_OPTIONS)
		self.assertEqual(call_kwargs["origin"].origin_type, "Gateway")
		self.assertEqual(call_kwargs["origin"].owner_user, "gateway-bot")
		self.assertEqual(run_policy.call_args.args[0], "pf-policy")


class TestPreFilterEnforceNoAgentNeeded(unittest.TestCase):
	def test_canned_reply_sent_and_event_succeeds(self):
		event = queued_agent_event()
		configured = gateway(
			pre_filter_mode="Enforce",
			pre_filter_policy="pf-policy",
			pre_filter_no_agent_reply="Thanks, no action needed right now.",
		)
		with patch(RUN_POLICY, return_value=success_result("no_agent_needed")), patch(
			"huf.ai.gateway_service._throttle_outbound_send"
		), patch("huf.ai.gateway_service._outbound_rate_cap", return_value=0), patch(
			"huf.ai.gateway_webhook.send_gateway_reply",
			return_value=SimpleNamespace(provider_message_id="tg-reply-1"),
		) as mock_send:
			result = pre_filter.run_gateway_pre_filter(configured, event)

		self.assertEqual(
			result,
			{"event_name": event.name, "status": "Succeeded", "provider_message_id": "tg-reply-1"},
		)
		mock_send.assert_called_once_with(configured, event, "Thanks, no action needed right now.")
		event.db_set.assert_called_with({"status": "Succeeded"})

	def test_no_canned_reply_configured_continues(self):
		event = queued_agent_event()
		configured = gateway(pre_filter_mode="Enforce", pre_filter_policy="pf-policy")
		with patch(RUN_POLICY, return_value=success_result("no_agent_needed")), patch(
			"huf.ai.gateway_webhook.send_gateway_reply"
		) as mock_send:
			result = pre_filter.run_gateway_pre_filter(configured, event)
		self.assertIsNone(result)
		mock_send.assert_not_called()
		event.db_set.assert_not_called()


class TestPreFilterShadowNeverGates(unittest.TestCase):
	def test_shadow_ignores_the_answer_and_always_continues(self):
		event = queued_agent_event()
		configured = gateway(pre_filter_mode="Shadow", pre_filter_policy="pf-policy")
		with patch(RUN_POLICY, return_value=success_result("spam")) as run_policy:
			result = pre_filter.run_gateway_pre_filter(configured, event)
		self.assertEqual(run_policy.call_args.kwargs["mode"], "Shadow")
		self.assertIsNone(result)
		event.db_set.assert_not_called()


class TestPreFilterFallsBackOnFailure(unittest.TestCase):
	@patch(PATCH_FRAPPE)
	def test_run_policy_exception_continues_and_logs(self, mock_frappe):
		mock_frappe.get_traceback.return_value = "Traceback (most recent call last):\nRuntimeError: boom"
		configured = gateway(pre_filter_mode="Enforce", pre_filter_policy="pf-policy")
		with patch(RUN_POLICY, side_effect=RuntimeError("boom")):
			result = pre_filter.run_gateway_pre_filter(configured, queued_agent_event())
		self.assertIsNone(result)
		mock_frappe.log_error.assert_called_once()

	def test_kill_switch_disabled_status_has_no_side_effects(self):
		event = queued_agent_event()
		configured = gateway(
			pre_filter_mode="Enforce", pre_filter_policy="pf-policy", pre_filter_no_agent_reply="hi"
		)
		with patch(RUN_POLICY, return_value=ServiceResult(status="disabled")), patch(
			"huf.ai.gateway_webhook.send_gateway_reply"
		) as mock_send:
			result = pre_filter.run_gateway_pre_filter(configured, event)
		self.assertIsNone(result)
		mock_send.assert_not_called()
		event.db_set.assert_not_called()

	def test_non_success_status_continues(self):
		configured = gateway(pre_filter_mode="Enforce", pre_filter_policy="pf-policy")
		with patch(RUN_POLICY, return_value=ServiceResult(status=DecisionStatus.TIMEOUT)):
			self.assertIsNone(pre_filter.run_gateway_pre_filter(configured, queued_agent_event()))

	def test_unrecognized_answer_continues(self):
		configured = gateway(pre_filter_mode="Enforce", pre_filter_policy="pf-policy")
		with patch(RUN_POLICY, return_value=success_result("continue")):
			self.assertIsNone(pre_filter.run_gateway_pre_filter(configured, queued_agent_event()))


if __name__ == "__main__":
	unittest.main()
