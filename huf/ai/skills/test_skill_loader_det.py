"""Deterministic T0 tests for skill selection and loading (no DB, no network, no LLM).

frappe.get_doc / frappe.db are replaced with in-memory fakes, so these run
without a site.
"""

import unittest
from types import SimpleNamespace
from unittest import mock

from huf.ai.skills import loader
from huf.ai.skills.auto_load import format_skill_content, is_injected_up_front
from huf.ai.skills.tool_merge import merge_skill_tools


class Doc(SimpleNamespace):
	def get(self, key, default=None):
		return getattr(self, key, default)


def skill(name, *, status="Active", auto_load=1, instructions="default", prompts=(), knowledge=(), mcp=()):
	return Doc(
		name=f"SK-{name}",
		skill_name=name,
		description=f"{name} desc",
		instructions=f"{name} instr" if instructions == "default" else instructions,
		status=status,
		auto_load=auto_load,
		skill_prompts=[Doc(prompt=p, usage=u) for p, u in prompts],
		skill_knowledge=list(knowledge),
		skill_mcp_servers=list(mcp),
	)


def row(skill_name, mode="Mandatory", auto_load=1, priority=0):
	return Doc(skill=f"SK-{skill_name}", mode=mode, auto_load=auto_load, priority=priority)


class FakeSite:
	"""Patches the frappe calls the loader makes."""

	def __init__(self, skills, rows, prompts=None):
		self.skills = {s.name: s for s in skills}
		self.rows = rows
		self.prompts = prompts or {}

	def get_doc(self, doctype, name):
		if doctype == "Skill":
			return self.skills[name]  # KeyError models a deleted skill
		if doctype == "Agent Prompt":
			return self.prompts[name]
		raise KeyError(doctype)

	def __enter__(self):
		agent = Doc(agent_skill=self.rows)
		self._ps = [
			mock.patch.object(loader, "_skill_doctypes_exist", return_value=True),
			mock.patch("huf.ai.agent.draft_context.agent_doc_for", return_value=agent),
			mock.patch.object(loader.frappe, "get_doc", side_effect=self.get_doc),
			mock.patch.object(loader.frappe, "db", mock.MagicMock(**{"exists.return_value": True}), create=True),
			mock.patch.object(loader, "latest_row", side_effect=lambda dt, n: n),
		]
		for p in self._ps:
			p.start()
		return self

	def __exit__(self, *a):
		for p in self._ps:
			p.stop()


class TestEntrySelection(unittest.TestCase):
	def test_inactive_and_missing_skills_are_skipped(self):
		skills = [skill("a"), skill("b", status="Archived")]
		rows = [row("a"), row("b"), row("ghost")]
		with FakeSite(skills, rows):
			names = [s.skill_name for s, _ in loader.get_agent_skill_entries("ag")]
		self.assertEqual(names, ["a"])

	def test_mode_filter(self):
		skills = [skill("a"), skill("b")]
		rows = [row("a", "Mandatory"), row("b", "Optional")]
		with FakeSite(skills, rows):
			self.assertEqual([s.skill_name for s in loader.get_agent_skills("ag", "Optional")], ["b"])
			self.assertEqual([s.skill_name for s in loader.get_agent_skills("ag", "Mandatory")], ["a"])
			self.assertEqual(len(loader.get_agent_skills("ag")), 2)

	def test_doctypes_missing_returns_empty(self):
		with mock.patch.object(loader, "_skill_doctypes_exist", return_value=False):
			self.assertEqual(loader.get_agent_skill_entries("ag"), [])

	def test_agent_resolution_failure_returns_empty(self):
		with (
			mock.patch.object(loader, "_skill_doctypes_exist", return_value=True),
			mock.patch("huf.ai.agent.draft_context.agent_doc_for", side_effect=RuntimeError("boom")),
		):
			self.assertEqual(loader.get_agent_skill_entries("ag"), [])

	def test_instruction_order_is_row_order_and_priority_is_not_used(self):
		# Documents current behaviour: Agent Skill.priority does not reorder skills.
		skills = [skill("first"), skill("second")]
		rows = [row("first", priority=1), row("second", priority=99)]
		with FakeSite(skills, rows):
			text = loader.get_skill_instructions("ag")
		self.assertLess(text.index("first instr"), text.index("second instr"))

	def test_instructions_strip_and_skip_blank(self):
		skills = [skill("a", instructions="  hello \n"), skill("b", instructions="   "), skill("c", instructions=None)]
		rows = [row("a"), row("b"), row("c")]
		with FakeSite(skills, rows):
			self.assertEqual(loader.get_skill_instructions("ag"), "hello")

	def test_no_skills_gives_empty_prompt_parts(self):
		with FakeSite([], []):
			self.assertEqual(loader.get_skill_instructions("ag"), "")
			self.assertEqual(loader.get_optional_skills_preamble("ag"), "")
			self.assertEqual(loader.get_skill_prompts("ag"), [])
			self.assertIsNone(loader.create_load_skill_tool("ag"))
			self.assertIsNone(loader.create_list_skills_tool("ag"))


class TestAutoLoadMatrix(unittest.TestCase):
	def test_string_and_numeric_flag_values(self):
		for sv, rv, expected in [("0", "1", False), ("1", "1", True), (True, False, False), (0.0, 1, False), ("1", None, True)]:
			with self.subTest(sv=sv, rv=rv):
				self.assertEqual(is_injected_up_front(Doc(auto_load=sv), Doc(mode="Optional", auto_load=rv)), expected)

	def test_missing_mode_counts_as_mandatory(self):
		self.assertTrue(is_injected_up_front(Doc(auto_load=0), Doc(auto_load=0)))
		self.assertTrue(is_injected_up_front(Doc(auto_load=0), Doc(mode=None, auto_load=0)))

	def test_format_skill_content(self):
		s = Doc(skill_name="x", instructions=" body ")
		self.assertEqual(format_skill_content(s, ["p1", "", "p2"]), "Skill 'x' loaded:\n\nbody\n\np1\n\np2")
		self.assertEqual(format_skill_content(Doc(skill_name="x", instructions=None), []), "Skill 'x' has no instructions.")


class TestPrompts(unittest.TestCase):
	def _prompts(self):
		return {
			"P1": Doc(prompt_body="sys body", is_active=1),
			"P2": Doc(prompt_body="user body", is_active=1),
			"OFF": Doc(prompt_body="off", is_active=0),
		}

	def test_active_only_usage_default_and_broken_skipped(self):
		s = skill("a", prompts=[("P1", None), ("P2", "User"), ("OFF", "System"), ("MISSING", "System")])
		with FakeSite([s], [row("a")], self._prompts()):
			out = loader.get_skill_prompts("ag")
		self.assertEqual(
			[(p["usage"], p["body"], p["skill"]) for p in out],
			[("System", "sys body", "a"), ("User", "user body", "a")],
		)

	def test_deferred_skill_prompts_not_injected_but_loadable(self):
		s = skill("lazy", auto_load=0, prompts=[("P1", "System")])
		with FakeSite([s], [row("lazy", "Optional", auto_load=1)], self._prompts()):
			self.assertEqual(loader.get_skill_prompts("ag"), [])
			out = loader.handle_load_skill("ag", " lazy ")
		self.assertIn("lazy instr", out)
		self.assertIn("sys body", out)

	def test_prompts_doctype_absent(self):
		s = skill("a", prompts=[("P1", "System")])
		with FakeSite([s], [row("a")], self._prompts()), mock.patch.object(loader.frappe, "db", mock.MagicMock(**{"exists.return_value": False}), create=True):
			self.assertEqual(loader.get_skill_prompts("ag"), [])


class TestKnowledgeAndMcp(unittest.TestCase):
	def test_mandatory_knowledge_dedupe_sort_defaults(self):
		s1 = skill("a", knowledge=[
			Doc(knowledge_source="low", mode="Mandatory", priority=1),
			Doc(knowledge_source="opt", mode="Optional", priority=50),
			Doc(knowledge_source=None, mode="Mandatory"),
		])
		s2 = skill("b", knowledge=[
			Doc(knowledge_source="high", mode="Mandatory", priority=9, max_chunks=2, token_budget=100),
			Doc(knowledge_source="low", mode="Mandatory", priority=99),  # duplicate ignored
		])
		with FakeSite([s1, s2], [row("a"), row("b")]):
			out = loader.get_mandatory_skill_knowledge("ag")
		self.assertEqual([o["knowledge_source"] for o in out], ["high", "low"])
		self.assertEqual(out[0]["max_chunks"], 2)
		self.assertEqual(out[0]["token_budget"], 100)
		self.assertEqual((out[1]["max_chunks"], out[1]["token_budget"], out[1]["priority"]), (5, 2000, 1))

	def test_mcp_servers_dedupe_and_disabled(self):
		def m(n, e=1):
			return Doc(mcp_server=n, enabled=e)

		s1 = skill("a", mcp=[m("s1"), m("off", 0), m(None)])
		s2 = skill("b", mcp=[m("s1"), m("s2")])
		with FakeSite([s1, s2], [row("a"), row("b")]):
			self.assertEqual(loader.get_agent_skill_mcp_servers("ag"), ["s1", "s2"])


class TestPreambleAndTools(unittest.TestCase):
	def test_preamble_marks_only_deferred_and_skips_mandatory(self):
		skills = [skill("m"), skill("lazy", auto_load=0), skill("eager")]
		rows = [row("m"), row("lazy", "Optional"), row("eager", "Optional")]
		with FakeSite(skills, rows):
			text = loader.get_optional_skills_preamble("ag")
		self.assertNotIn("- m:", text)
		self.assertIn("- lazy: lazy desc (not loaded yet)", text)
		self.assertIn("- eager: eager desc\n", text)
		self.assertIn("Call load_skill", text)

	def test_preamble_without_deferred_has_no_load_hint(self):
		with FakeSite([skill("e")], [row("e", "Optional")]):
			self.assertNotIn("load_skill", loader.get_optional_skills_preamble("ag"))

	def test_load_skill_by_docname_and_unknown(self):
		with FakeSite([skill("a")], [row("a")]):
			self.assertIn("a instr", loader.handle_load_skill("ag", "SK-a"))
			self.assertIn("not attached", loader.handle_load_skill("ag", ""))
			self.assertIn("not attached", loader.handle_load_skill("ag", "zzz"))

	def test_list_skills(self):
		with FakeSite([skill("a"), skill("b", status="Archived")], [row("a"), row("b")]):
			self.assertEqual(loader.handle_list_skills("ag"), "Skills available to this agent:\n- a: a desc")
		with FakeSite([], []):
			self.assertEqual(loader.handle_list_skills("ag"), "No skills are attached to this agent.")

	def test_load_skill_tool_only_when_deferred(self):
		with FakeSite([skill("e")], [row("e", "Optional")]):
			self.assertIsNone(loader.create_load_skill_tool("ag"))
		with FakeSite([skill("l", auto_load=0)], [row("l", "Optional")]):
			with mock.patch("huf.ai.sdk_tools.create_function_tool", return_value="TOOL") as c:
				self.assertEqual(loader.create_load_skill_tool("ag"), "TOOL")
			self.assertEqual(c.call_args.kwargs["name"], "load_skill")
			self.assertEqual(c.call_args.kwargs["extra_args"], {"agent_name": "ag"})


class TestMergeSkillTools(unittest.TestCase):
	def _t(self, n):
		return SimpleNamespace(name=n)

	def test_dedupes_by_name_and_keeps_order(self):
		tools = [self._t("a")]
		out = merge_skill_tools(tools, [self._t("a"), self._t("b"), self._t("b"), self._t("c")])
		self.assertIs(out, tools)
		self.assertEqual([t.name for t in tools], ["a", "b", "c"])

	def test_desktop_gated_names_skipped(self):
		from huf.ai.tools._registry import DESKTOP_TOOL_NAMES

		desktop = sorted(DESKTOP_TOOL_NAMES)[0]
		tools = merge_skill_tools([], [self._t(desktop), self._t("ok")])
		self.assertEqual([t.name for t in tools], ["ok"])


if __name__ == "__main__":
	unittest.main()
