"""The Run Agent tool must hand the calling run to the child so Max Depth counts the hop."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.handlers import agent_runner


class TestRunAgentToolDepth(unittest.TestCase):
	def test_child_is_enqueued_with_the_parent_run(self):
		target = SimpleNamespace(provider="Google", model="m", name="B")
		budget = MagicMock()
		enqueue = MagicMock(return_value=SimpleNamespace(id="job1"))
		with (
			patch.object(agent_runner.frappe.db, "exists", return_value=True),
			patch.object(agent_runner.frappe, "get_doc", return_value=target),
			patch("huf.ai.agent.integration._is_user_allowed", return_value=True),
			patch.object(agent_runner, "get_current_budget", return_value=budget),
			patch.object(agent_runner, "estimate_run_cost", return_value=0),
			patch.object(agent_runner, "enqueue", enqueue),
		):
			out = agent_runner.handle_run_agent(
				"B", "go", agent_name="A", agent_run_id="RUN-A", conversation_id="C1"
			)
		self.assertEqual(out["status"], "Queued")
		self.assertEqual(enqueue.call_args.kwargs["parent_run_id"], "RUN-A")
		budget.check_depth.assert_called_once()


class TestAwakenCarriesTheRun(unittest.TestCase):
	def test_failure_awaken_of_the_invoking_agent_is_queued_as_a_child_of_the_run(self):
		from huf.ai.agent import integration

		enqueue = MagicMock()
		with patch.object(integration, "enqueue_job", enqueue), patch.object(integration.frappe, "publish_realtime"):
			integration._notify_sub_agent_failure("B", "boom", "CONV-A", "A", "api", "ext", parent_run="RUN-B")
		self.assertEqual(enqueue.call_args.kwargs["parent_run_id"], "RUN-B")
		self.assertEqual(enqueue.call_args.kwargs["agent_name"], "A")
