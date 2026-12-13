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

	def test_unsaved_table_edits_and_grants_reach_the_run_and_leave_nothing(self):
		"""Unsaved knowledge/MCP/skill rows are handed to the run; an approved grant is cleared and nothing is left."""
		from huf.ai import draft_approvals
		from huf.testing.factories import make_knowledge_source, make_mcp_server

		ks, mcp = make_knowledge_source(), make_mcp_server()
		skill = frappe.get_doc({"doctype": "Skill", "title": f"R14 {frappe.generate_hash(length=6)}",
			"status": "Active", "source_type": "Local"}).insert(ignore_permissions=True)
		overrides = {
			"agent_knowledge": [{"knowledge_source": ks.name}],
			"agent_mcp_server": [{"mcp_server": mcp.name}],
			"agent_skill": [{"skill": skill.name, "mode": "Mandatory"}],
		}
		seen = {}
		from huf.ai.agent import integration

		def spy(**kw):
			seen.update(kw)
			seen["grants_during"] = bool(getattr(frappe.local, "huf_draft_approvals", None))
			return {"response": REPLY}

		with patch.object(integration, "_execute_agent_run", side_effect=spy):
			res = agent_form_api.run_agent_draft_test(
				self.agent.name, "hello", overrides,
				[{"tool": "t", "grant_key": "h", "nonce": draft_approvals.issue_nonce("h", self.agent.name)}],
			)
		sent = seen["draft_overrides"]
		self.assertEqual([r["knowledge_source"] for r in sent["agent_knowledge"]], [ks.name])
		self.assertEqual([r["mcp_server"] for r in sent["agent_mcp_server"]], [mcp.name])
		self.assertEqual([r["skill"] for r in sent["agent_skill"]], [skill.name])
		self.assertTrue(seen["grants_during"])
		self.assertIsNone(getattr(frappe.local, "huf_draft_approvals", None))  # grant cleared after the run
		self.assertEqual(res["ignored_overrides"], [])
		self.assertEqual(_draft_counts(), self.before)
		saved = frappe.get_doc("Agent", self.agent.name)
		self.assertEqual(len(saved.agent_knowledge) + len(saved.agent_mcp_server) + len(saved.agent_skill), 0)
		draft_approvals.clear_grants()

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
		self.assertEqual(out["error_code"], "multi_run_skipped")
		self.assertEqual(_draft_counts(), self.before)

	def test_approval_parked_tool_call_persists_awaiting_approval_not_failed(self):
		from huf.ai.agent.integration import process_tool_call

		conv = make_agent_conversation(agent=self.agent.name, channel="Chat")
		run = make_agent_run(conversation=conv.name, agent=self.agent.name)
		call = frappe.get_doc(
			{"doctype": "Agent Tool Call", "agent_run": run.name, "call_id": "c-park", "status": "Queued"}
		).insert(ignore_permissions=True)
		process_tool_call(
			agent_run=run.name, conversation=conv.name, result={"approval_required": True, "message": "needs approval"},
			is_output=True, tool_call_id="c-park",
		)
		row = frappe.db.get_value("Agent Tool Call", call.name, ["status", "error_message"], as_dict=True)
		self.assertEqual(row.status, "Awaiting Approval")
		self.assertFalse(row.error_message)

	def test_multi_run_eval_channel_finalizes_run_without_orchestration(self):
		from huf.ai.agent.integration import _execute_agent_run

		frappe.db.set_value("Agent", self.agent.name, "enable_multi_run", 1)
		conv = make_agent_conversation(agent=self.agent.name, channel="eval")
		run = make_agent_run(conversation=conv.name, agent=self.agent.name, status="Started", run_kind="eval")
		with patch("huf.ai.orchestration.orchestrator.create_orchestration") as create:
			res = _execute_agent_run(
				agent_name=self.agent.name, run_id=run.name, conversation_id=conv.name, prompt="p",
				provider=None, model=None, channel_id="eval", skip_user_message=True, draft_overrides={"temperature": 0.5},
			)
		create.assert_not_called()
		self.assertTrue(res.get("multi_run_skipped"))
		row = frappe.db.get_value("Agent Run", run.name, ["status", "error_message"], as_dict=True)
		self.assertEqual(row.status, "Failed")
		self.assertIn("multi-step orchestration", row.error_message)

	def test_multi_run_overrides_outside_draft_or_eval_still_orchestrate(self):
		from huf.ai.agent.integration import _execute_agent_run

		frappe.db.set_value("Agent", self.agent.name, "enable_multi_run", 1)
		conv = make_agent_conversation(agent=self.agent.name, channel="Chat")
		run = make_agent_run(conversation=conv.name, agent=self.agent.name, status="Started")
		with patch("huf.ai.orchestration.orchestrator.create_orchestration", return_value="ORCH-X") as create:
			res = _execute_agent_run(
				agent_name=self.agent.name, run_id=run.name, conversation_id=conv.name, prompt="p",
				provider=None, model=None, channel_id="Chat", skip_user_message=True, draft_overrides={"temperature": 0.5},
			)
		create.assert_called_once()
		self.assertEqual(res.get("orchestration_id"), "ORCH-X")

	def test_failed_run_spend_fields_record_tool_round_usage(self):
		from huf.ai.agent.integration import _spend_fields_for_failed_run

		fields = _spend_fields_for_failed_run({"input_tokens": 300, "output_tokens": 40, "total_tokens": 340}, 0.0123)
		self.assertEqual(fields["input_tokens"], 300)
		self.assertEqual(fields["output_tokens"], 40)
		self.assertEqual(fields["total_tokens"], 340)
		self.assertAlmostEqual(fields["cost"], 0.0123)
		self.assertEqual(_spend_fields_for_failed_run(None, 0.5), {"cost": 0.5})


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
