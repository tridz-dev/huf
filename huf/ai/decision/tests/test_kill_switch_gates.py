"""Kill-switch gates for test_deployment and run_shadow_job (pure mocks)."""

from __future__ import annotations

import unittest
from unittest import mock

import frappe

from huf.ai.decision.api import setup as setup_api
from huf.ai.decision.service import shadow


class TestKillSwitchGates(unittest.TestCase):
	def test_test_deployment_off_throws_without_backend_call(self):
		with (
			mock.patch.object(setup_api, "require_capability"),
			mock.patch.object(setup_api, "is_runtime_enabled", return_value=False),
			mock.patch.object(setup_api.frappe, "get_doc") as get_doc,
			mock.patch.object(setup_api, "DecisionRuntime") as runtime,
			mock.patch.object(setup_api, "_", side_effect=lambda m: m),
			mock.patch.object(setup_api.frappe, "throw", side_effect=frappe.ValidationError) as throw,
		):
			with self.assertRaises(frappe.ValidationError):
				setup_api.test_deployment("dep")
			self.assertIn("Turn on the Decision Runtime", throw.call_args[0][0])
			get_doc.assert_not_called()
			runtime.assert_not_called()

	def test_run_shadow_job_off_returns_early_without_provider_call(self):
		with (
			mock.patch.object(shadow, "is_runtime_enabled", return_value=False),
			mock.patch.object(shadow, "_resolve_policy") as resolve,
			mock.patch.object(shadow, "_execute_inline") as execute,
			mock.patch.object(shadow.frappe, "logger") as logger,
		):
			self.assertIsNone(shadow.run_shadow_job(policy="p", state={}, candidates=[]))
			resolve.assert_not_called()
			execute.assert_not_called()
			logger.return_value.debug.assert_called_once()


class TestDecideToolKillSwitch(unittest.TestCase):
	def test_build_decide_tool_returns_none_when_not_enabled(self):
		from huf.ai.decision.decide_tool import tool as decide_tool_module

		with (
			mock.patch.object(decide_tool_module, "decide_tool_enabled", return_value=False),
			mock.patch.object(decide_tool_module, "get_agent_tool_bindings") as bindings,
		):
			self.assertIsNone(decide_tool_module.build_decide_tool(mock.Mock(name="agent")))
			bindings.assert_not_called()


class TestReplayKillSwitch(unittest.TestCase):
	def test_replay_policy_off_throws_without_replaying(self):
		from huf.ai.decision import evaluation
		from huf.ai.decision.api import evaluation as evaluation_api

		with (
			mock.patch.object(evaluation_api, "require_capability"),
			mock.patch.object(evaluation_api, "is_runtime_enabled", return_value=False),
			mock.patch.object(evaluation_api, "_", side_effect=lambda m: m),
			mock.patch.object(evaluation_api.frappe, "throw", side_effect=frappe.ValidationError) as throw,
			mock.patch.object(evaluation, "replay_policy") as replay,
		):
			with self.assertRaises(frappe.ValidationError):
				evaluation_api.replay_policy("dc", "dpv")
			self.assertIn("Turn on the Decision Runtime", throw.call_args[0][0])
			replay.assert_not_called()
