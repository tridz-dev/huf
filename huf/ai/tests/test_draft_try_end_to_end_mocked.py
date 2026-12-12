# Track-Item: r8-knowledge-safety
"""Draft (unsaved) knowledge / MCP / skills carried end to end through the Try entry point.

No DB, no model call: ``_execute_agent_run`` is the real wrapper, the impl is a stand-in that calls
the same loaders the runner uses, including through the sync-to-async thread bridge.
"""

import asyncio
import unittest
from unittest.mock import patch

import frappe

from huf.ai.agent import integration
from huf.ai.agent.draft.context import agent_rows, current_draft_agent, draft_agent_context


class _Doc(frappe._dict):
	pass


def _draft(name="Agent-A", ks=("KS-draft",)):
	return _Doc(
		name=name,
		agent_name=name,
		agent_knowledge=[_Doc(knowledge_source=k, enabled=1, mode="Optional") for k in ks],
		agent_mcp_server=[_Doc(mcp_server="MCP-draft", enabled=1)],
		agent_skill=[],
	)


class TestUnnamedLookup(unittest.TestCase):
	def test_unnamed_lookup_never_returns_a_draft(self):
		with draft_agent_context(_draft()):
			self.assertIsNone(current_draft_agent(None))
			self.assertIsNone(current_draft_agent(""))
			self.assertIsNone(current_draft_agent("Other-Agent"))
			self.assertIsNotNone(current_draft_agent("Agent-A"))

	def test_sub_agent_lookup_sees_saved_rows_not_parent_draft(self):
		with draft_agent_context(_draft()), patch("frappe.get_all", return_value=["saved"]) as ga:
			self.assertEqual(agent_rows("Sub-Agent", "agent_knowledge"), ["saved"])
			ga.assert_called_once()


class TestTryEndToEnd(unittest.TestCase):
	def _run_try(self, observe):
		cleaned = {"agent_knowledge": [{"knowledge_source": "KS-draft"}]}
		with patch.object(integration, "apply_draft_overrides", side_effect=lambda doc, o: _draft()), \
				patch.object(frappe, "get_doc", return_value=_Doc(name="Agent-A")), \
				patch.object(integration, "_execute_agent_run_impl", side_effect=lambda *a, **k: observe()):
			return integration._execute_agent_run(agent_name="Agent-A", run_id="r", conversation_id="c", draft_overrides=cleaned)

	def test_runner_loaders_resolve_draft_rows(self):
		def observe():
			return [r.knowledge_source for r in agent_rows("Agent-A", "agent_knowledge")], \
				[r.mcp_server for r in agent_rows("Agent-A", "agent_mcp_server")]

		self.assertEqual(self._run_try(observe), (["KS-draft"], ["MCP-draft"]))
		self.assertIsNone(current_draft_agent("Agent-A"))  # reset after the run

	def test_draft_survives_the_thread_bridge_under_a_running_loop(self):
		"""The bridge runs the coroutine in a worker thread when a loop is already running."""

		async def lookup():
			doc = current_draft_agent("Agent-A")
			return [r.knowledge_source for r in doc.agent_knowledge] if doc else None

		def observe():
			async def outer():
				with patch.object(frappe, "init"), patch.object(frappe, "connect"), patch.object(frappe, "destroy"):
					return integration._run_async_safely(lookup())

			return asyncio.run(outer())

		self.assertEqual(self._run_try(observe), ["KS-draft"])

	def test_removed_draft_source_is_not_allowed(self):
		"""A source the draft removed must not be searchable during the Try run."""
		from huf.ai.knowledge import tool

		def observe():
			with patch.object(tool, "apply_scope", side_effect=lambda x: x), \
					patch("huf.ai.skills.loader.get_agent_skills", return_value=[]):
				return tool._get_allowed_knowledge_sources("Agent-A")

		cleaned = {"agent_knowledge": []}
		with patch.object(integration, "apply_draft_overrides", side_effect=lambda d, o: _draft(ks=())), \
				patch.object(frappe, "get_doc", return_value=_Doc(name="Agent-A")), \
				patch.object(integration, "_execute_agent_run_impl", side_effect=lambda *a, **k: observe()):
			out = integration._execute_agent_run(agent_name="Agent-A", draft_overrides=cleaned)
		self.assertEqual(out, [])


if __name__ == "__main__":
	unittest.main()
