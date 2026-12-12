"""DB-backed tests for eval sets, runs, comparison and the whitelisted API.

Uses the built-in ``fake`` backend: a select question always answers its first option, a judge
answers 0.5, which the scorer treats as undecided (an abstention, never correct), so the
case sets only label the select question to get a known accuracy.
"""

from __future__ import annotations

import json
import uuid
from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision.api import eval_sets
from huf.ai.decision.evaluation import runner
from huf.ai.decision.tests._helpers import make_user_unthrottled, purge_class_users


def _definition(policy_id: str) -> dict:
	return {
		"policy_id": policy_id,
		"fallback_action": "fallback_default",
		"store_state": True,
		"state_bindings": [{"name": "state", "path": "$"}],
		"questions": [
			{
				"id": "route",
				"kind": "select",
				"instructions": "Pick the queue.",
				"options": [
					{"id": "billing", "description": "Billing"},
					{"id": "sales", "description": "Sales"},
				],
			},
			{
				"id": "urgent",
				"kind": "judge",
				"instructions": "Is it urgent?",
				"positive_criteria": "The customer is blocked.",
			},
		],
	}


class TestEvalRuns(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls._prev_switch = frappe.db.get_single_value("Agent Settings", "decision_runtime_enabled")
		frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", 1)
		suffix = uuid.uuid4().hex[:8]
		cls.suffix = suffix
		cls.provider = frappe.get_doc(
			{
				"doctype": "AI Provider",
				"provider_name": f"EvalProv{suffix}",
				"provider_brand": "other",
				"api_base_url": "https://example.test",
				"api_key": "test-secret-key",
			}
		).insert(ignore_permissions=True)
		cls.ai_model = frappe.get_doc(
			{
				"doctype": "AI Model",
				"model_name": f"eval-ai-{suffix}",
				"provider": cls.provider.name,
				"modalities": "Decision",
			}
		).insert(ignore_permissions=True)
		cls.model_class = frappe.get_doc(
			{
				"doctype": "Decision Model Class",
				"class_key": f"eval_class_{suffix}",
				"class_name": "Eval Class",
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		cls.family = frappe.get_doc(
			{
				"doctype": "Decision Model Family",
				"family_key": f"eval_family_{suffix}",
				"family_name": "Eval Family",
				"adapter_id": "fake",
				"model_class": cls.model_class.name,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		cls.decision_model = frappe.get_doc(
			{
				"doctype": "Decision Model",
				"model_key": f"eval-model-{suffix}",
				"model_name": "Eval Model",
				"family": cls.family.name,
				"canonical_version": "1.0",
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		cls.deployments = []
		for index in range(2):
			cls.deployments.append(
				frappe.get_doc(
					{
						"doctype": "Decision Deployment",
						"deployment_key": f"eval-dep-{index}-{suffix}",
						"deployment_name": f"Eval Dep {index}",
						"decision_model": cls.decision_model.name,
						"ai_model": cls.ai_model.name,
						"provider": cls.provider.name,
						"provider_model_id": cls.ai_model.name,
						"wire_protocol": "systemone",
						"priority": 100 - index,
						"enabled": 1,
						"is_default_for_model": 1 if index == 0 else 0,
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		cls.policy = frappe.get_doc(
			{
				"doctype": "Decision Policy",
				"policy_name": f"Eval Policy {suffix}",
				"purpose": "Tool Selection",
				"default_model": cls.decision_model.name,
				"enabled": 1,
				"definition_json": frappe.as_json(_definition(f"eval-{suffix}")),
			}
		).insert(ignore_permissions=True)
		cls.version = cls.policy.publish_version()
		cls.author = make_user_unthrottled(roles=("Huf Manager",)).email
		cls.plain_user = make_user_unthrottled(roles=()).email

	@classmethod
	def tearDownClass(cls):
		purge_class_users(cls)
		frappe.set_user("Administrator")
		for run in frappe.get_all("Decision Eval Run", filters={"policy": cls.policy.name}, pluck="name"):
			frappe.delete_doc("Decision Eval Run", run, ignore_permissions=True, force=True)
		for name in frappe.get_all("Decision Call", filters={"policy": cls.policy.name}, pluck="name"):
			frappe.delete_doc("Decision Call", name, ignore_permissions=True, ignore_missing=True, force=True)
		for name in frappe.get_all("Decision Eval Set", filters={"policy": cls.policy.name}, pluck="name"):
			frappe.delete_doc("Decision Eval Set", name, ignore_permissions=True, force=True)
		frappe.db.set_value(
			"Decision Policy", cls.policy.name, "current_version", None, update_modified=False
		)
		for version in frappe.get_all(
			"Decision Policy Version", filters={"policy": cls.policy.name}, pluck="name"
		):
			frappe.delete_doc("Decision Policy Version", version, ignore_permissions=True, force=True)
		frappe.delete_doc("Decision Policy", cls.policy.name, ignore_permissions=True, force=True)
		for dep in cls.deployments:
			frappe.delete_doc("Decision Deployment", dep, ignore_permissions=True, ignore_missing=True)
		for doctype, name in (
			("Decision Model", cls.decision_model.name),
			("Decision Model Family", cls.family.name),
			("Decision Model Class", cls.model_class.name),
			("AI Model", cls.ai_model.name),
			("AI Provider", cls.provider.name),
		):
			frappe.delete_doc(doctype, name, ignore_permissions=True, ignore_missing=True)
		frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", cls._prev_switch)
		frappe.db.commit()
		super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")

	# -- helpers --------------------------------------------------------------------------

	def _cases(self, count=20):
		# fake answers route=billing (and an undecided 0.5 for urgent, so urgent is left unlabelled):
		# even cases expect billing, odd cases expect sales.
		return [
			{
				"state_json": json.dumps({"text": f"ticket {i}"}),
				"expected_json": json.dumps(
					{"route": "billing"} if i % 2 == 0 else {"route": "sales"}
				),
				"tags": "even" if i % 2 == 0 else "odd",
				"weight": 1,
			}
			for i in range(count)
		]

	def _make_set(self, count=20):
		return eval_sets.save_eval_set(
			{"title": "Tickets", "policy": self.policy.name, "cases": self._cases(count)}
		)["name"]

	def _run(self, eval_set, deployments=None, version=None):
		deployments = deployments or self.deployments
		with mock.patch("frappe.enqueue") as enqueue:
			run = eval_sets.start_eval_run(eval_set, deployments, version)["eval_run"]
		self.assertTrue(enqueue.called)
		runner.execute_eval_run(run, frappe.session.user)
		return run

	# -- tests ----------------------------------------------------------------------------

	def test_run_over_two_deployments(self):
		name = self._make_set(20)
		run = self._run(name)
		data = eval_sets.get_eval_run(run)
		self.assertEqual(data["status"], "Done")
		self.assertEqual(len(data["results"]), 40)
		self.assertEqual(data["progress"], {"done": 40, "total": 40})
		for dep in self.deployments:
			dep_metrics = data["metrics"]["by_deployment"][dep]
			self.assertAlmostEqual(dep_metrics["accuracy"], 0.5)
			self.assertEqual(dep_metrics["n_cases"], 20)
			self.assertIn("p95_latency_ms", dep_metrics)
			self.assertIn("route", dep_metrics["per_question"])
		calls = frappe.get_all(
			"Decision Call", filters={"eval_run": run}, fields=["name", "mode", "surface", "origin_type"]
		)
		self.assertEqual(len(calls), 40)
		self.assertTrue(all(call.mode == "Manual" and call.surface == runner.EVAL_SURFACE for call in calls))
		self.assertTrue(all(call.origin_type == runner.EVAL_ORIGIN_TYPE for call in calls))

	def test_run_has_no_side_effects(self):
		name = self._make_set(4)
		before = {dt: frappe.db.count(dt) for dt in ("Agent Run", "Agent Flow Run")}
		with (
			mock.patch("huf.ai.decision.binding.run_surface") as surface,
			mock.patch("huf.ai.decision.flow_router.route_policy", create=True) as router,
		):
			self._run(name, self.deployments[:1])
		surface.assert_not_called()
		router.assert_not_called()
		after = {dt: frappe.db.count(dt) for dt in ("Agent Run", "Agent Flow Run")}
		self.assertEqual(before, after)

	def test_failing_call_is_recorded_as_error(self):
		name = self._make_set(4)
		real = runner.service.run_policy
		calls = {"n": 0}

		def flaky(*args, **kwargs):
			calls["n"] += 1
			if calls["n"] == 1:
				raise RuntimeError("provider down")
			return real(*args, **kwargs)

		with mock.patch.object(runner.service, "run_policy", side_effect=flaky):
			run = self._run(name, self.deployments[:1])
		data = eval_sets.get_eval_run(run)
		self.assertEqual(data["status"], "Done")
		self.assertEqual(data["results"][0]["outcome"], "error")
		self.assertEqual(data["results"][0]["error_code"], "RuntimeError")
		self.assertGreater(data["metrics"]["by_deployment"][self.deployments[0]]["error_rate"], 0)

	def test_kill_switch_blocks_start_but_reads_work(self):
		name = self._make_set(2)
		run = self._run(name, self.deployments[:1])
		frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", 0)
		try:
			with self.assertRaises(frappe.ValidationError):
				eval_sets.start_eval_run(name, self.deployments[:1])
			self.assertEqual(eval_sets.get_eval_run(run)["status"], "Done")
			self.assertTrue(eval_sets.list_eval_sets()["sets"])
		finally:
			frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", 1)

	def test_validation_errors(self):
		name = self._make_set(2)
		with self.assertRaises(frappe.ValidationError):
			eval_sets.start_eval_run(name, [])
		with self.assertRaises(frappe.ValidationError):
			eval_sets.start_eval_run(name, ["no-such-deployment"])
		with self.assertRaises(frappe.ValidationError):
			eval_sets.start_eval_run(name, self.deployments[:1], 999)
		empty = eval_sets.save_eval_set({"title": "Empty", "policy": self.policy.name, "cases": []})["name"]
		with self.assertRaises(frappe.ValidationError):
			eval_sets.start_eval_run(empty, self.deployments[:1])

	def test_policy_version_number_resolves(self):
		name = self._make_set(2)
		number = frappe.db.get_value(
			"Decision Policy Version",
			self.version.name if hasattr(self.version, "name") else self.version,
			"version_number",
		)
		run = self._run(name, self.deployments[:1], number)
		self.assertEqual(eval_sets.get_eval_run(run)["policy_version"], number)

	def test_cancel_before_start(self):
		name = self._make_set(2)
		with mock.patch("frappe.enqueue"):
			run = eval_sets.start_eval_run(name, self.deployments[:1])["eval_run"]
		self.assertEqual(eval_sets.cancel_eval_run(run)["status"], "Cancelled")
		runner.execute_eval_run(run, frappe.session.user)
		self.assertEqual(eval_sets.get_eval_run(run)["status"], "Cancelled")
		self.assertEqual(eval_sets.get_eval_run(run)["results"], [])

	def test_compare_two_runs(self):
		name = self._make_set(6)
		first = self._run(name, self.deployments[:1])
		second = self._run(name, self.deployments[:1])
		out = eval_sets.compare_eval_runs([first, second])
		self.assertTrue(out["fingerprint_match"])
		self.assertEqual(len(out["rows"]), 2)
		self.assertEqual(out["case_diffs"], [])
		# Editing a label changes the fingerprint.
		doc = frappe.get_doc("Decision Eval Set", name)
		doc.cases[0].expected_json = json.dumps({"route": "sales", "urgent": False})
		doc.save()
		third = self._run(name, self.deployments[:1])
		out = eval_sets.compare_eval_runs([first, third])
		self.assertFalse(out["fingerprint_match"])
		self.assertTrue(eval_sets.get_eval_run(first)["set_changed"])

	def test_import_cases_append_replace_and_errors(self):
		name = self._make_set(2)
		csv_text = "state.text,expected.route,expected.urgent\nhello,billing,yes\nbad,nope,yes\nhi,sales,no\n"
		out = eval_sets.import_cases(name, csv_text, "append")
		self.assertEqual(out["imported"], 2)
		self.assertEqual(len(out["errors"]), 1)
		self.assertEqual(out["case_count"], 4)
		out = eval_sets.import_cases(name, csv_text, "replace")
		self.assertEqual(out["case_count"], 2)
		out = eval_sets.import_cases(name, "state.text,expected.route\nx,unknown\n", "replace")
		self.assertEqual(out["imported"], 0)
		self.assertEqual(out["case_count"], 2)

	def test_cases_from_calls_skips_without_state(self):
		name = self._make_set(2)
		self._run(name, self.deployments[:1])
		out = eval_sets.cases_from_calls(self.policy.name, {"surface": runner.EVAL_SURFACE})
		self.assertEqual(out["scanned"], len(out["cases"]) + out["skipped"])
		for case in out["cases"]:
			self.assertEqual(set(json.loads(case["expected_json"])), {"route", "urgent"})

	def test_save_rejects_unknown_question(self):
		with self.assertRaises(frappe.ValidationError):
			eval_sets.save_eval_set(
				{
					"title": "Bad",
					"policy": self.policy.name,
					"cases": [{"state_json": "{}", "expected_json": json.dumps({"zzz": "a"})}],
				}
			)

	def test_permissions(self):
		name = self._make_set(2)
		calls = [
			lambda: eval_sets.list_eval_sets(),
			lambda: eval_sets.get_eval_set(name),
			lambda: eval_sets.save_eval_set({"title": "x", "policy": self.policy.name, "cases": []}),
			lambda: eval_sets.delete_eval_set(name),
			lambda: eval_sets.import_cases(name, "state.t,expected.route\nx,billing\n"),
			lambda: eval_sets.cases_from_calls(self.policy.name),
			lambda: eval_sets.start_eval_run(name, self.deployments[:1]),
			lambda: eval_sets.get_eval_run("EVR-00000"),
			lambda: eval_sets.list_eval_runs(),
			lambda: eval_sets.compare_eval_runs(["a", "b"]),
			lambda: eval_sets.cancel_eval_run("EVR-00000"),
			lambda: eval_sets.get_eval_trend(name),
		]
		frappe.set_user(self.plain_user)
		for call in calls:
			with self.assertRaises(frappe.PermissionError):
				call()

	def test_author_without_run_cannot_start(self):
		name = self._make_set(2)
		frappe.set_user("Administrator")
		with mock.patch("huf.ai.decision.api.eval_sets.require_capability") as require:

			def only_author(capability):
				if capability == "decision.run":
					raise frappe.PermissionError

			require.side_effect = only_author
			with self.assertRaises(frappe.PermissionError):
				eval_sets.start_eval_run(name, self.deployments[:1])

	def test_trend_reads_stored_metrics(self):
		name = self._make_set(2)
		self._run(name, self.deployments[:1])
		points = eval_sets.get_eval_trend(name)["points"]
		self.assertEqual(len(points), 1)
		self.assertAlmostEqual(points[0]["accuracy"], 0.5)
