"""T0 static contract for the seeded Hub Orchestrator (seed JSON, tool list, playbook merge, seeding)."""

import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.app_seeding import hub_orchestrator as ho
from huf.ai.tools._registry import ALL_INTEGRATION_TOOLS

SEED = Path(ho.__file__).resolve().parents[2] / "huf" / "agents" / ho.SEED_FILE
REGISTRY = {t["tool_name"]: t for t in ALL_INTEGRATION_TOOLS}

# Write tools that carry neither a `confirm` parameter nor requires_confirmation in the registry.
# They are gated elsewhere (agent-level approval, pairing/setup flow). Adding a tool here must be a
# conscious decision; a new unlisted unconfirmed write tool fails the test.
UNCONFIRMED_WRITE_ALLOWLIST = {
	"delegate_to_agent",
	"fork_flow_to_draft",
	"dry_run_flow",
	"test_solution",
	"approve_pairing_code",
	"setup_gateway",
}


def seed():
	return json.loads(SEED.read_text(encoding="utf-8"))


class TestSeedFile(unittest.TestCase):
	def test_identity_and_flags(self):
		d = seed()
		self.assertEqual(d["agent_name"], ho.HUB_AGENT_NAME)
		self.assertEqual(d["is_system"], 1)
		self.assertEqual(d["allow_chat"], 1)
		self.assertEqual(d["allow_guest"], 0)

	def test_provider_and_model_not_in_seed(self):
		d = seed()
		for key in ("provider", "model", "agent_tool", "api_key"):
			self.assertNotIn(key, d)

	def test_no_plaintext_credentials_in_seed(self):
		text = SEED.read_text(encoding="utf-8")
		for pattern in (r"sk-[A-Za-z0-9]{20,}", r"AIza[0-9A-Za-z_\-]{30,}", r"xox[bp]-", r"Bearer\s+[A-Za-z0-9\-_.]{20,}"):
			self.assertIsNone(re.search(pattern, text), pattern)

	def test_has_marker_and_single_playbook_block(self):
		text = seed()["instructions"]
		self.assertIn(ho.INSTRUCTIONS_MARKER, text)
		self.assertEqual(len(re.findall(r"\[FLOW BUILDER PLAYBOOK v\d+\]", text)), 1)
		self.assertEqual(len(re.findall(r"\[/FLOW BUILDER PLAYBOOK v\d+\]", text)), 1)
		block, version = ho._playbook_block(text)
		self.assertTrue(block)
		self.assertGreaterEqual(version, 1)

	def test_run_immediately_is_a_boolean_flag(self):
		# the hub chat streams (run_immediately=1); pin the value so a change is deliberate
		self.assertIn(seed()["run_immediately"], (0, 1))
		self.assertEqual(seed()["run_immediately"], 1)

	def test_valid_json_numeric_ranges(self):
		d = seed()
		self.assertTrue(0 <= d["temperature"] <= 2)
		self.assertGreater(d["max_turns"], 0)
		self.assertGreater(d["history_limit"], 0)


class TestToolList(unittest.TestCase):
	def test_no_duplicates(self):
		self.assertEqual(len(ho.BUILDER_TOOL_NAMES), len(set(ho.BUILDER_TOOL_NAMES)))

	def test_every_tool_is_in_registry_with_dotted_handler(self):
		for name in ho.BUILDER_TOOL_NAMES:
			with self.subTest(tool=name):
				self.assertIn(name, REGISTRY)
				self.assertRegex(REGISTRY[name]["function_path"], r"^huf(\.\w+)+$")

	def test_every_tool_has_side_effect_classification(self):
		for name in ho.BUILDER_TOOL_NAMES:
			with self.subTest(tool=name):
				self.assertIn(REGISTRY[name].get("side_effect"), ("read", "write", "none"))

	def test_unconfirmed_write_tools_are_pinned(self):
		unconfirmed = set()
		for name in ho.BUILDER_TOOL_NAMES:
			t = REGISTRY[name]
			params = {p.get("fieldname") for p in t.get("parameters", [])}
			if t.get("side_effect") == "write" and "confirm" not in params and not t.get("requires_confirmation"):
				unconfirmed.add(name)
		self.assertEqual(unconfirmed, UNCONFIRMED_WRITE_ALLOWLIST)

	def test_read_tools_do_not_take_destructive_params(self):
		for name in ho.BUILDER_TOOL_NAMES:
			t = REGISTRY[name]
			if t.get("side_effect") == "read":
				with self.subTest(tool=name):
					self.assertFalse(name.startswith(("delete_", "update_", "publish_")))

	def test_registry_tool_names_unique(self):
		self.assertEqual(len(REGISTRY), len(ALL_INTEGRATION_TOOLS))

	def test_playbook_tools_exist(self):
		block, _ = ho._playbook_block(seed()["instructions"])
		mentioned = set(re.findall(r"\b[a-z]+(?:_[a-z0-9]+)+\b", block)) & set(REGISTRY)
		self.assertTrue(mentioned)
		self.assertLessEqual(mentioned, set(REGISTRY))
		for name in mentioned & set(ho.BUILDER_TOOL_NAMES):
			self.assertIn(name, REGISTRY)

	def test_instructions_name_hub_tools_that_the_hub_has(self):
		text = seed()["instructions"]
		for name in ("delegate_to_agent", "find_existing_agents", "discover_site_capabilities", "ask_user"):
			self.assertIn(name, ho.BUILDER_TOOL_NAMES)
			self.assertIn(name, text)


class TestPlaybookMerge(unittest.TestCase):
	def blk(self, v, body="x"):
		return f"[FLOW BUILDER PLAYBOOK v{v}]\n{body}\n[/FLOW BUILDER PLAYBOOK v{v}]"

	def test_no_block_in_seed_is_noop(self):
		self.assertIsNone(ho._merge_playbook("anything", "no block"))

	def test_appended_when_site_has_none(self):
		out = ho._merge_playbook("admin text\n\n", self.blk(2))
		self.assertTrue(out.startswith("admin text"))
		self.assertIn(self.blk(2), out)

	def test_upgraded_in_place_keeping_admin_text(self):
		current = "head\n" + self.blk(1, "old") + "\ntail"
		out = ho._merge_playbook(current, self.blk(2, "new"))
		self.assertEqual(out, "head\n" + self.blk(2, "new") + "\ntail")

	def test_same_or_newer_version_untouched(self):
		self.assertIsNone(ho._merge_playbook(self.blk(2), self.blk(2, "other")))
		self.assertIsNone(ho._merge_playbook(self.blk(3), self.blk(2)))

	def test_empty_current(self):
		self.assertIn("PLAYBOOK v1", ho._merge_playbook("", self.blk(1)))

	def test_idempotent(self):
		once = ho._merge_playbook("t", self.blk(2))
		self.assertIsNone(ho._merge_playbook(once, self.blk(2)))


class FakeAgent:
	def __init__(self, existing=()):
		self.rows = [SimpleNamespace(tool=t) for t in existing]

	def get(self, key):
		return self.rows

	def append(self, key, row):
		self.rows.append(SimpleNamespace(**row))


class TestAttachTools(unittest.TestCase):
	def _attach(self, agent, known):
		fake = SimpleNamespace(db=SimpleNamespace(exists=lambda dt, name: name in known))
		with patch.object(ho, "frappe", fake):
			return ho._attach_builder_tools(agent)

	def test_attaches_only_known_tools_and_is_idempotent(self):
		agent = FakeAgent()
		known = set(ho.BUILDER_TOOL_NAMES[:5])
		self.assertTrue(self._attach(agent, known))
		self.assertEqual({r.tool for r in agent.rows}, known)
		self.assertFalse(self._attach(agent, known))
		self.assertEqual(len(agent.rows), 5)

	def test_picks_up_newly_synced_tools_without_duplicating(self):
		agent = FakeAgent(existing=[ho.BUILDER_TOOL_NAMES[0]])
		self.assertTrue(self._attach(agent, set(ho.BUILDER_TOOL_NAMES)))
		tools = [r.tool for r in agent.rows]
		self.assertEqual(len(tools), len(set(tools)))
		self.assertEqual(set(tools), set(ho.BUILDER_TOOL_NAMES))

	def test_nothing_known_adds_nothing(self):
		agent = FakeAgent()
		self.assertFalse(self._attach(agent, set()))
		self.assertEqual(agent.rows, [])


class TestSeedingFlow(unittest.TestCase):
	def test_second_run_does_not_insert_again(self):
		calls = []
		with (
			patch.object(ho, "frappe", SimpleNamespace(db=SimpleNamespace(exists=lambda *a: True))),
			patch.object(ho, "provision_hub_orchestrator", lambda: calls.append("prov")),
			patch.object(ho, "ensure_hub_orchestrator_tools", lambda: calls.append("tools")),
			patch.object(ho, "ensure_hub_orchestrator_instructions", lambda: calls.append("instr")),
		):
			self.assertFalse(ho.create_hub_orchestrator_agent())
		self.assertEqual(calls, ["prov", "tools", "instr"])

	def _instructions(self, current, seeded):
		store = {"instructions": current}
		fake = SimpleNamespace(
			db=SimpleNamespace(
				exists=lambda *a: True,
				get_value=lambda dt, n, f: store[f],
				set_value=lambda dt, n, f, v: store.__setitem__(f, v),
			)
		)
		with patch.object(ho, "frappe", fake), patch.object(ho, "_load_seed_data", lambda: {"instructions": seeded}), patch.object(ho, "logger"):
			return ho.ensure_hub_orchestrator_instructions(), store["instructions"]

	def test_legacy_instructions_replaced_by_seed(self):
		changed, out = self._instructions("old prompt", "NEW " + ho.INSTRUCTIONS_MARKER)
		self.assertTrue(changed)
		self.assertEqual(out, "NEW " + ho.INSTRUCTIONS_MARKER)

	def test_admin_edits_survive_when_marker_present(self):
		cur = f"admin edited {ho.INSTRUCTIONS_MARKER} [FLOW BUILDER PLAYBOOK v1]a[/FLOW BUILDER PLAYBOOK v1]"
		seeded = f"seed {ho.INSTRUCTIONS_MARKER} [FLOW BUILDER PLAYBOOK v2]b[/FLOW BUILDER PLAYBOOK v2]"
		changed, out = self._instructions(cur, seeded)
		self.assertTrue(changed)
		self.assertTrue(out.startswith("admin edited"))
		self.assertIn("PLAYBOOK v2", out)
		changed2, out2 = self._instructions(out, seeded)
		self.assertFalse(changed2)
		self.assertEqual(out2, out)

	def test_identical_or_empty_seed_is_noop(self):
		self.assertFalse(self._instructions("same", "same")[0])
		self.assertFalse(self._instructions("cur", "")[0])

	def test_no_agent_returns_false(self):
		with patch.object(ho, "frappe", SimpleNamespace(db=SimpleNamespace(exists=lambda *a: False))):
			self.assertFalse(ho.ensure_hub_orchestrator_instructions())
			self.assertFalse(ho.ensure_hub_orchestrator_tools())
			self.assertFalse(ho.provision_hub_orchestrator())


if __name__ == "__main__":
	unittest.main()
