# Track-Item: SEC-10
"""REAL-BENCH tests for run_agent_draft_test (Try it) and the draft purge job.

Only the model call (huf.ai.run.RunProvider.run, the provider/litellm boundary used by
integration._execute_agent_run) is mocked; the Agent Run insert, the run_kind Select
validation and the cleanup really execute.

Run: bench --site <site> run-tests --module huf.ai.tests.test_agent_draft_test_bench
(requires `bench migrate` so Agent Run.run_kind has the draft_test option)
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai.agent import agent_form_api
from huf.testing.factories import make_agent, make_agent_conversation, make_agent_run

REPLY = "mocked draft reply"


def _fake_result():
	return SimpleNamespace(new_items=[], final_output=REPLY, usage=None, cost=0)


def _draft_counts():
	return {
		"runs": frappe.db.count("Agent Run", {"run_kind": "draft_test"}),
		"convs": frappe.db.count("Agent Conversation", {"channel": "draft_test"}),
		"msgs": frappe.db.count(
			"Agent Message",
			{"conversation": ["in", frappe.get_all("Agent Conversation", {"channel": "draft_test"}, pluck="name") or ["__none__"]]},
		),
	}


class TestAgentDraftTestBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.cache.delete_value(frappe.cache.make_key("huf_draft_test_rl:Administrator"))
		self.agent = make_agent()
		self.before = _draft_counts()

	def tearDown(self):
		frappe.set_user("Administrator")
		convs = frappe.get_all("Agent Conversation", {"agent": self.agent.name}, pluck="name")
		for c in convs:
			runs = frappe.get_all("Agent Run", {"conversation": c}, pluck="name")
			if runs:
				frappe.db.delete("Agent Tool Call", {"agent_run": ["in", runs]})
			frappe.db.delete("Agent Message", {"conversation": c})
			frappe.db.delete("Agent Run", {"conversation": c})
			frappe.db.delete("Agent Conversation", {"name": c})
		frappe.db.delete("Agent Run", {"agent": self.agent.name})
		frappe.db.delete("Agent", {"name": self.agent.name})
		frappe.db.commit()

	def test_success_returns_reply_and_leaves_nothing(self):
		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(return_value=_fake_result())):
			res = agent_form_api.run_agent_draft_test(self.agent.name, "hello")
		self.assertIn(REPLY, res["response"] or "")
		self.assertIsNone(res["agent_run_id"])
		self.assertEqual(_draft_counts(), self.before)
		self.assertFalse(frappe.db.exists("Agent Run", {"agent": self.agent.name}))
		self.assertFalse(frappe.db.exists("Agent Conversation", {"agent": self.agent.name}))

	def test_failure_inside_run_leaves_nothing(self):
		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(side_effect=RuntimeError("boom"))):
			try:
				agent_form_api.run_agent_draft_test(self.agent.name, "hello")
			except Exception:
				pass
		self.assertEqual(_draft_counts(), self.before)
		self.assertFalse(frappe.db.exists("Agent Run", {"agent": self.agent.name}))
		self.assertFalse(frappe.db.exists("Agent Conversation", {"agent": self.agent.name}))

	def test_purge_removes_stale_draft_and_spares_normal(self):
		old = add_to_date(now_datetime(), hours=-3)
		stale = make_agent_conversation(agent=self.agent.name, channel="draft_test")
		stale_run = make_agent_run(conversation=stale.name, agent=self.agent.name, run_kind="draft_test")
		normal = make_agent_conversation(agent=self.agent.name, channel="Chat")
		normal_run = make_agent_run(conversation=normal.name, agent=self.agent.name)
		for dt, n in (
			("Agent Conversation", stale.name),
			("Agent Run", stale_run.name),
			("Agent Conversation", normal.name),
			("Agent Run", normal_run.name),
		):
			frappe.db.set_value(dt, n, "creation", old, update_modified=False)

		agent_form_api.purge_draft_test_records()

		self.assertFalse(frappe.db.exists("Agent Conversation", stale.name))
		self.assertFalse(frappe.db.exists("Agent Run", stale_run.name))
		self.assertTrue(frappe.db.exists("Agent Conversation", normal.name))
		self.assertTrue(frappe.db.exists("Agent Run", normal_run.name))

	def test_purge_never_deletes_non_draft_conversation_of_a_draft_run(self):
		old = add_to_date(now_datetime(), hours=-3)
		normal = make_agent_conversation(agent=self.agent.name, channel="Chat")
		run = make_agent_run(conversation=normal.name, agent=self.agent.name, run_kind="draft_test")
		frappe.db.set_value("Agent Run", run.name, "creation", old, update_modified=False)

		agent_form_api.purge_draft_test_records()

		self.assertFalse(frappe.db.exists("Agent Run", run.name))
		self.assertTrue(frappe.db.exists("Agent Conversation", normal.name))

	def test_purge_sweeps_orphan_draft_conversation(self):
		old = add_to_date(now_datetime(), hours=-3)
		conv = make_agent_conversation(agent=self.agent.name, channel="draft_test")
		frappe.db.set_value("Agent Conversation", conv.name, "creation", old, update_modified=False)
		agent_form_api.purge_draft_test_records()
		self.assertFalse(frappe.db.exists("Agent Conversation", conv.name))

	def test_multi_run_draft_test_creates_no_orchestration(self):
		frappe.db.set_value("Agent", self.agent.name, "enable_multi_run", 1)
		frappe.db.commit()
		before = frappe.db.count("Agent Orchestration")
		with patch("huf.ai.orchestration.orchestrator.create_orchestration") as create:
			out = agent_form_api.run_agent_draft_test(self.agent.name, "do a big thing", {})
		create.assert_not_called()
		self.assertEqual(frappe.db.count("Agent Orchestration"), before)
		self.assertFalse(out["success"])
		self.assertEqual(out["error_code"], "multi_run_started")
		self.assertEqual(_draft_counts(), self.before)

	def test_approval_pending_tool_call_is_not_failed(self):
		from huf.ai.run_budget import tool_result_error, tool_result_pending_approval

		parked = {"approval_required": True, "message": "needs approval"}
		self.assertIsNone(tool_result_error(parked))
		self.assertTrue(tool_result_pending_approval(parked))
		self.assertFalse(tool_result_pending_approval({"success": True}))




class TestDraftToolTrace(IntegrationTestCase):
	def tearDown(self):
		frappe.flags.huf_tool_trace = None

	def test_trace_records_raw_args_only_when_enabled(self):
		from huf.ai.sdk_tools import _trace_tool_call

		_trace_tool_call("T", '{"qty": "abc"}', '{"success": false}')
		self.assertIsNone(frappe.flags.get("huf_tool_trace"))
		frappe.flags.huf_tool_trace = []
		_trace_tool_call("T", '{"qty": "abc"}', '{"success": false}')
		self.assertEqual(frappe.flags.huf_tool_trace[0]["tool_args"], '{"qty": "abc"}')
		self.assertEqual(frappe.flags.huf_tool_trace[0]["tool"], "T")

	def test_failed_run_still_returns_tool_calls(self):
		frappe.set_user("Administrator")
		frappe.cache.delete_value(frappe.cache.make_key("huf_draft_test_rl:Administrator"))
		agent = make_agent()

		async def boom(*a, **k):
			from huf.ai.sdk_tools import _trace_tool_call

			_trace_tool_call("Items_Create", '{"qty": 0}', '{"success": true}')
			raise RuntimeError("Password not found for AI Provider X api_key")

		try:
			with patch("huf.ai.run.RunProvider.run", new=boom):
				out = agent_form_api.run_agent_draft_test(agent.name, "hi")
			self.assertFalse(out["success"])
			self.assertEqual(out["tool_calls"][0]["tool_args"], '{"qty": 0}')
		finally:
			frappe.db.delete("Agent Run", {"agent": agent.name})
			frappe.db.delete("Agent", {"name": agent.name})
			frappe.db.commit()


class TestProviderDraftSampling(IntegrationTestCase):
	def test_load_agent_doc_applies_draft_overrides(self):
		from huf.ai.providers import litellm as prov

		agent = make_agent()
		doc = prov._load_agent_doc(
			{"agent_name": agent.name, "draft_overrides": {"temperature": 1.3, "top_p": 0.9}}
		)
		self.assertEqual(doc.temperature, 1.3)
		self.assertEqual(doc.top_p, 0.9)
		self.assertNotEqual(frappe.get_doc("Agent", agent.name).temperature, 1.3)

	def test_anthropic_thinking_forces_temperature_one_and_drops_top_p(self):
		from huf.ai.providers import litellm as prov

		kw = {"temperature": 0.2, "top_p": 0.9, "thinking": {"type": "enabled", "budget_tokens": 1024}}
		prov._apply_anthropic_thinking_sampling(kw)
		self.assertEqual(kw["temperature"], 1)
		self.assertNotIn("top_p", kw)
		kw2 = {"temperature": 0.2, "top_p": 0.9}
		prov._apply_anthropic_thinking_sampling(kw2)
		self.assertEqual(kw2, {"temperature": 0.2, "top_p": 0.9})

	def test_safe_trim_messages_handles_list_content(self):
		from huf.ai.providers import litellm as prov

		msgs = [
			{"role": "system", "content": [{"type": "text", "text": "sys"}]},
			{"role": "user", "content": "hi"},
		]
		self.assertEqual(len(prov._safe_trim_messages(msgs, "gemini/gemini-flash-latest")), 2)
