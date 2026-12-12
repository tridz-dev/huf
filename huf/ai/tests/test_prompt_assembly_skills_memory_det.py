"""T0: system prompt assembly in AgentManager.create_agent for skills and memory (no DB, no LLM).

The model provider is a spy; the Agents SDK Agent is built for real so the final
``instructions`` string is what a model would receive.
"""

import unittest
from unittest import mock

from huf.ai.agent.integration import AgentManager


def _manager(**doc):
	m = AgentManager.__new__(AgentManager)
	d = mock.MagicMock()
	d.enable_conversation_data = False
	d.enable_memory = False
	d.allow_chat = False
	d.voice_enabled = 0
	d.agent_name = "ag"
	for k, v in doc.items():
		setattr(d, k, v)
	m.agent_doc = d
	m.effective_model = "test-model"
	m.provider = mock.MagicMock()
	m.provider.get_model.return_value = "test-model"
	m.tools = []
	m.desktop_ctx = None
	return m


def _build(manager, *, instr="BASE", skill_instr="", preamble="", prompts=(), injected=None, conv=None):
	with (
		mock.patch("huf.ai.prompt_resolver.resolve_prompt", return_value=instr),
		mock.patch("huf.ai.skills.loader.get_skill_instructions", return_value=skill_instr),
		mock.patch("huf.ai.skills.loader.get_optional_skills_preamble", return_value=preamble),
		mock.patch("huf.ai.skills.loader.get_skill_prompts", return_value=list(prompts)),
		mock.patch("huf.ai.memory.injection.build_memory_injection", return_value=injected) as inj,
		mock.patch("huf.ai.agent.integration.frappe.db", mock.MagicMock(**{"get_value.return_value": None}), create=True),
	):
		agent = manager.create_agent(memory_query="q", conversation_id=conv)
	return agent.instructions, inj


class TestSkillSectionsInPrompt(unittest.TestCase):
	def test_order_base_skill_preamble_system_prompts(self):
		text, _ = _build(
			_manager(),
			skill_instr="SKILL",
			preamble="PREAMBLE",
			prompts=[{"usage": "System", "body": "SYS1"}, {"usage": "User", "body": "USR"}, {"usage": "System", "body": "SYS2"}],
		)
		idx = [text.index(x) for x in ("BASE", "SKILL", "PREAMBLE", "SYS1", "SYS2")]
		self.assertEqual(idx, sorted(idx))
		self.assertNotIn("USR", text)

	def test_no_skills_leaves_base_only(self):
		text, _ = _build(_manager())
		self.assertTrue(text.startswith("BASE"))
		self.assertNotIn("Optional skills", text)

	def test_skill_loader_failure_does_not_break_agent(self):
		m = _manager()
		with (
			mock.patch("huf.ai.prompt_resolver.resolve_prompt", return_value="BASE"),
			mock.patch("huf.ai.skills.loader.get_skill_instructions", side_effect=RuntimeError("x")),
			mock.patch("huf.ai.agent.integration.frappe.log_error") as log,
			mock.patch("huf.ai.agent.integration.frappe.db", mock.MagicMock(), create=True),
		):
			agent = m.create_agent()
		self.assertIn("BASE", agent.instructions)
		log.assert_called_once()


class TestMemorySectionsInPrompt(unittest.TestCase):
	def test_memory_disabled_no_section_and_no_injection_call(self):
		text, inj = _build(_manager())
		self.assertNotIn("LONG-TERM MEMORY", text)
		inj.assert_not_called()

	def test_search_and_write_flag_matrix(self):
		for s, w in [(True, True), (True, False), (False, True), (False, False)]:
			with self.subTest(search=s, write=w):
				text, _ = _build(_manager(enable_memory=True, enable_memory_search_tool=s, enable_memory_write_tool=w))
				self.assertEqual("search_memory_records" in text, s)
				self.assertEqual("save_memory_record" in text, w)
				self.assertEqual("LONG-TERM MEMORY" in text, s or w)

	def test_injected_memory_appended_with_query_and_conversation(self):
		m = _manager(enable_memory=True)
		text, inj = _build(m, injected="<retrieved_memory>fact</retrieved_memory>", conv="c1")
		self.assertIn("<retrieved_memory>fact</retrieved_memory>", text)
		inj.assert_called_once_with(m.agent_doc, "c1", "q")

	def test_injection_failure_is_swallowed(self):
		m = _manager(enable_memory=True)
		with (
			mock.patch("huf.ai.prompt_resolver.resolve_prompt", return_value="BASE"),
			mock.patch("huf.ai.skills.loader.get_skill_instructions", return_value=""),
			mock.patch("huf.ai.skills.loader.get_optional_skills_preamble", return_value=""),
			mock.patch("huf.ai.skills.loader.get_skill_prompts", return_value=[]),
			mock.patch("huf.ai.memory.injection.build_memory_injection", side_effect=RuntimeError("db down")),
			mock.patch("huf.ai.agent.integration.frappe.log_error") as log,
			mock.patch("huf.ai.agent.integration.frappe.db", mock.MagicMock(), create=True),
		):
			agent = m.create_agent()
		self.assertIn("BASE", agent.instructions)
		self.assertEqual(log.call_args.kwargs["title"], "Memory Injection Failed")

	def test_conversation_data_section_toggle(self):
		on, _ = _build(_manager(enable_conversation_data=True))
		off, _ = _build(_manager())
		self.assertIn("set_conversation_data", on)
		self.assertNotIn("set_conversation_data", off)


if __name__ == "__main__":
	unittest.main()
