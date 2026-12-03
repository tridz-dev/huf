"""Tests for the hub solution-asset tools (T06-PR7). Needs a bench site.

Run with: bench --site <site> run-tests --module huf.ai.flow.builder.tests.test_solution_assets
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.app_seeding.hub_orchestrator import BUILDER_TOOL_NAMES
from huf.ai.evals.dataset_io import validate_case_dict
from huf.ai.flow.builder import service
from huf.ai.tools import _registry
from huf.ai.tools.hub import solution_assets as sa

TOOLS = ("propose_procedure", "create_procedure_from_proposal", "draft_skill", "propose_eval_cases")


def _tool():
	return frappe.get_all("Agent Tool Function", pluck="name", limit=1)[0]


class TestPureHelpers(IntegrationTestCase):
	def test_make_case_valid_and_deterministic(self):
		a = sa.make_case("x", 1, "hi", "must pass", ["t"], {"k": 1}, expected_tools=["a"])
		b = sa.make_case("x", 1, "hi", "must pass", ["t"], {"k": 1}, expected_tools=["a"])
		self.assertEqual(a, b)
		self.assertEqual(validate_case_dict(a), [])
		self.assertEqual(a["criteria"], a["rubric"])
		self.assertIn(sa.CASE_TAG, a["tags"])

	def test_registered_and_attached(self):
		names = {t["tool_name"] for t in _registry.SOLUTION_ASSET_TOOLS}
		self.assertEqual(names, set(TOOLS))
		self.assertTrue(set(TOOLS) <= set(BUILDER_TOOL_NAMES))
		for t in _registry.SOLUTION_ASSET_TOOLS:
			self.assertTrue(t["function_path"].startswith("huf.ai.tools.hub.solution_assets."))

	def test_default_store_persists_nothing(self):
		self.assertEqual(sa.EvalStore().save([{"case_id": "a"}])["saved"], 0)


class TestSolutionAssets(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._flows = []

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _flow(self, ops):
		return service.create_flow_draft("T06-PR7 fixture", ops=ops, confirm=True)["flow_id"]

	def _schedule_flow(self):
		return self._flow(
			[
				{"op": "add_node", "type": "trigger.schedule", "id": "t1", "config": {"cron": "0 9 * * *"}},
				{"op": "set_trigger", "node_id": "t1"},
				{"op": "remove_node", "node_id": "empty_trigger"},
			]
		)

	def test_procedure_proposal_and_two_phase_create(self):
		fid = self._schedule_flow()
		proposal = sa.propose_procedure(flow_id=fid)
		self.assertTrue(proposal["ok"])
		before = frappe.db.count("Agent Procedure")
		preview = sa.create_procedure_from_proposal(flow_id=fid)
		self.assertFalse(preview["applied"])
		self.assertEqual(frappe.db.count("Agent Procedure"), before)
		if not proposal["proposable"]:
			self.assertFalse(preview["ok"])
			return
		done = sa.create_procedure_from_proposal(flow_id=fid, confirm="true")
		self.assertTrue(done["applied"])
		self.assertEqual(frappe.db.get_value("Agent Procedure", done["procedure"]["name"], "status"), "Draft")
		self.assertEqual(done["validation"]["flow_only_nodes"], [])
		self.assertFalse(done["validation"]["promotion"]["approved"])

	def test_flow_with_agent_step_not_proposable(self):
		fid = self._flow(
			[
				{"op": "add_node", "type": "trigger.schedule", "id": "t1", "config": {"cron": "0 9 * * *"}},
				{"op": "set_trigger", "node_id": "t1"},
				{"op": "remove_node", "node_id": "empty_trigger"},
			]
		)
		with patch(
			"huf.ai.procedure.conversion.analyze_conversion",
			return_value=type(
				"R",
				(),
				{"convertible": False, "reason": "agent step", "blocking_nodes": (("a", "agent.run"),)},
			)(),
		):
			res = sa.create_procedure_from_proposal(flow_id=fid, confirm=True)
		self.assertFalse(res["ok"])
		self.assertFalse(res["applied"])

	def test_source_arguments(self):
		with self.assertRaises(frappe.ValidationError):
			sa.propose_procedure()
		with self.assertRaises(frappe.ValidationError):
			sa.propose_procedure(flow_id="a", agent_run="b")

	def test_skill_preview_create_and_forbidden(self):
		tool = _tool()
		pre = sa.draft_skill(name="T06PR7 Skill", instructions="Do x", tools=[tool])
		self.assertFalse(pre["applied"])
		self.assertFalse(frappe.db.exists("Skill", pre["preview"]["skill_name"]))
		done = sa.draft_skill(name="T06PR7 Skill", instructions="Do x", tools=[tool], confirm=True)
		doc = frappe.get_doc("Skill", done["skill"])
		self.assertEqual((doc.status, doc.source_type, doc.auto_load), ("Draft", "Local", 0))
		self.assertEqual([r.tool for r in doc.skill_tools], [tool])

	def test_skill_rejects_code_unknown_tool_and_missing_fields(self):
		tool = _tool()
		with self.assertRaises(frappe.ValidationError):
			sa.draft_skill(name="S", instructions="x", tools=[{"tool": tool, "function_path": "os.system"}])
		with self.assertRaises(frappe.ValidationError):
			sa.draft_skill(name="S", instructions="x", function_path="os.system")
		with self.assertRaises(frappe.ValidationError):
			sa.draft_skill(name="S", instructions="x", tools=["no_such_tool_zz"])
		with self.assertRaises(frappe.ValidationError):
			sa.draft_skill(name="S", instructions="  ")
		with self.assertRaises(frappe.ValidationError):
			sa.draft_skill(name="", instructions="x")

	def test_eval_cases_for_flow_run_through_schema(self):
		fid = self._schedule_flow()
		res = sa.propose_eval_cases(flow_id=fid, n=3)
		self.assertTrue(res["cases"])
		self.assertIsNone(res["saved"])
		for case in res["cases"]:
			self.assertEqual(validate_case_dict(case), [])
			self.assertTrue(case["criteria"])
		self.assertEqual(res, sa.propose_eval_cases(flow_id=fid, n=3))

	def test_eval_cases_save_requires_confirm_and_skips_duplicates(self):
		ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "T06PR7 ds", "target_type": "Agent"}
		).insert()
		cases = [sa.make_case("t06", i, f"q{i}", "ok", ["agent"], {"agent": "a"}) for i in (1, 2)]
		with patch.object(sa, "_agent_cases", return_value=(cases, "Agent")):
			pre = sa.propose_eval_cases(agent="a", n=2, dataset=ds.name)
			self.assertTrue(pre["preview_only"])
			self.assertEqual(frappe.db.count("Evaluation Case", {"dataset": ds.name}), 0)
			saved = sa.propose_eval_cases(agent="a", n=2, dataset=ds.name, confirm=True)["saved"]
			self.assertEqual(saved["saved"], 2)
			again = sa.propose_eval_cases(agent="a", n=2, dataset=ds.name, confirm=True)["saved"]
			self.assertEqual((again["saved"], again["skipped"]), (0, 2))
		self.assertEqual(frappe.db.count("Evaluation Case", {"dataset": ds.name}), 2)

	def test_eval_dataset_target_mismatch_and_unknown(self):
		fid = self._schedule_flow()
		ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "T06PR7 agent ds", "target_type": "Agent"}
		).insert()
		with self.assertRaises(frappe.ValidationError):
			sa.propose_eval_cases(flow_id=fid, dataset=ds.name)
		with self.assertRaises(frappe.DoesNotExistError):
			sa.propose_eval_cases(flow_id=fid, dataset="nope-zz")
		with self.assertRaises(frappe.ValidationError):
			sa.propose_eval_cases()

	def test_eval_cases_for_agent(self):
		agent = frappe.get_all("Agent", pluck="name", limit=1)
		if not agent:
			self.skipTest("no agent on site")
		res = sa.propose_eval_cases(agent=agent[0], n=4)
		self.assertGreaterEqual(len(res["cases"]), 3)
		self.assertEqual(len({c["case_id"] for c in res["cases"]}), len(res["cases"]))

	def test_permission_denied_for_non_builder(self):
		frappe.set_user("Guest")
		for fn, kw in (
			(sa.propose_procedure, {"flow_id": "x"}),
			(sa.create_procedure_from_proposal, {"flow_id": "x", "confirm": True}),
			(sa.draft_skill, {"name": "S", "instructions": "x", "confirm": True}),
			(sa.propose_eval_cases, {"flow_id": "x"}),
		):
			with self.assertRaises(frappe.PermissionError):
				fn(**kw)

	def test_kill_switch(self):
		with patch.object(frappe, "conf", frappe._dict({"huf_hub_flow_builder_enabled": 0})):
			with self.assertRaises(frappe.PermissionError):
				sa.draft_skill(name="S", instructions="x")
