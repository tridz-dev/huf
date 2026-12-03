"""Pure tests for flow tool eligibility (no database)."""

import copy
import unittest

from huf.ai.flow.tool_exposure.eligibility import ineligibility_reasons, tool_name_problem

GOOD = {
	"entry": ["t"],
	"nodes": [
		{"id": "t", "type": "trigger.webhook", "config": {}, "next": "o"},
		{"id": "o", "type": "output", "config": {"value": 1}},
	],
	"contract": {"input_schema": {"type": "object", "properties": {"q": {"type": "string"}}}},
}
ACTIVE = {"status": "Active"}


class TestEligibility(unittest.TestCase):
	def test_eligible(self):
		self.assertEqual(ineligibility_reasons(ACTIVE, GOOD, True), [])

	def test_draft_refused(self):
		self.assertTrue(ineligibility_reasons({"status": "Draft"}, GOOD, True))

	def test_no_version_refused(self):
		self.assertTrue(any("version" in r for r in ineligibility_reasons(ACTIVE, GOOD, False)))

	def test_app_owned_refused(self):
		self.assertTrue(any("App-owned" in r for r in ineligibility_reasons(ACTIVE, GOOD, True, "someapp")))

	def test_missing_or_empty_schema_refused(self):
		g = copy.deepcopy(GOOD)
		g["contract"]["input_schema"] = {"type": "object"}
		self.assertTrue(any("input schema" in r for r in ineligibility_reasons(ACTIVE, g, True)))
		del g["contract"]
		self.assertTrue(any("input schema" in r for r in ineligibility_reasons(ACTIVE, g, True)))

	def test_interactive_nodes_refused(self):
		for t in ("human.approval", "wait", "handoff", "agent.run", "human.input"):
			g = copy.deepcopy(GOOD)
			g["nodes"].insert(1, {"id": "x", "type": t, "config": {}})
			self.assertTrue(any("wait" in r for r in ineligibility_reasons(ACTIVE, g, True)), t)

	def test_no_output_refused(self):
		g = copy.deepcopy(GOOD)
		g["nodes"] = g["nodes"][:1]
		self.assertTrue(any("output" in r for r in ineligibility_reasons(ACTIVE, g, True)))

	def test_unset_trigger_and_bad_graph(self):
		g = copy.deepcopy(GOOD)
		g["nodes"][0]["type"] = "trigger.unset"
		self.assertTrue(any("starting step" in r for r in ineligibility_reasons(ACTIVE, g, True)))
		self.assertTrue(ineligibility_reasons(ACTIVE, None, True))

	def test_tool_name(self):
		self.assertIsNone(tool_name_problem(None))
		self.assertIsNone(tool_name_problem("ok_name-1"))
		self.assertTrue(tool_name_problem("bad name!"))
		self.assertTrue(tool_name_problem("x" * 49))
