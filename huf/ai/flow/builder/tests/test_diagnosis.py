# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""Unit tests for T06-PR8 deterministic run diagnosis (pure, no database)."""

import unittest

from huf.ai.flow.builder import diagnosis

GRAPH = {
	"nodes": [
		{"id": "trigger", "type": "trigger.manual", "config": {}},
		{"id": "send", "type": "tool.call", "config": {"tool_id": "x", "input": "Hello {customer}"}},
		{"id": "cond", "type": "condition", "config": {"expression": "a"}, "_label": "Check amount"},
	]
}


def _failed_run(error, node="send"):
	return {"name": "FR-1", "status": "Failed", "last_error": error, "current_node_id": node}


class TestClassify(unittest.TestCase):
	def test_each_failure_class_is_matched(self):
		cases = {
			'No one answered "Approve" in time, so the run was stopped.': diagnosis.APPROVAL_TIMEOUT,
			"You do not have permission to create Sales Invoice records.": diagnosis.TOOL_PERMISSION_DENIED,
			"Rate limit exceeded from provider, retry later": diagnosis.PROVIDER_ERROR,
			"Cannot compare text with number": diagnosis.CONDITION_TYPE_MISMATCH,
			"Unknown variable 'customer'.": diagnosis.MISSING_VARIABLE,
			"Something unexpected happened": diagnosis.UNKNOWN,
		}
		for text, expected in cases.items():
			with self.subTest(text=text):
				self.assertEqual(diagnosis.classify(text)[0], expected)

	def test_structured_evidence_raises_confidence(self):
		self.assertEqual(
			diagnosis.classify("provider 429", structured=True), (diagnosis.PROVIDER_ERROR, "high")
		)
		self.assertEqual(diagnosis.classify("provider 429"), (diagnosis.PROVIDER_ERROR, "medium"))

	def test_empty_or_none_is_unknown_low_confidence(self):
		self.assertEqual(diagnosis.classify(None), (diagnosis.UNKNOWN, "low"))
		self.assertEqual(diagnosis.classify("   "), (diagnosis.UNKNOWN, "low"))


class TestDiagnose(unittest.TestCase):
	def test_successful_run_reports_no_failure_and_no_ops(self):
		result = diagnosis.diagnose({"status": "Success", "last_error": ""}, [], GRAPH)
		self.assertIsNone(result["cause_code"])
		self.assertIsNone(result["failed_node"])
		self.assertEqual(result["suggested_patch"], {"ops": []})

	def test_waiting_run_is_not_a_failure(self):
		result = diagnosis.diagnose({"status": "Waiting Approval", "current_node_id": "send"}, [], GRAPH)
		self.assertIsNone(result["cause_code"])
		self.assertIn("waiting approval", result["explanation"])

	def test_failed_tool_call_names_the_step_and_its_evidence(self):
		calls = [
			{"flow_node_id": "trigger", "tool": "x", "status": "Completed", "error_message": ""},
			{
				"flow_node_id": "send",
				"tool": "frappe_create_record",
				"status": "Failed",
				"error_message": "You do not have permission to create Invoice.",
			},
		]
		result = diagnosis.diagnose(_failed_run("step failed"), calls, GRAPH)
		self.assertEqual(result["failed_node"], "send")
		self.assertEqual(result["cause_code"], diagnosis.TOOL_PERMISSION_DENIED)
		self.assertEqual(result["confidence"], "high")
		self.assertEqual(result["evidence"][0]["source"], "tool_call")
		self.assertEqual(result["suggested_patch"], {"ops": []})
		self.assertIn("No automatic fix", result["explanation"])

	def test_missing_variable_gets_exact_clear_op_when_one_value_refers_to_it(self):
		result = diagnosis.diagnose(_failed_run("Unknown variable 'customer'."), [], GRAPH)
		self.assertEqual(result["cause_code"], diagnosis.MISSING_VARIABLE)
		self.assertEqual(
			result["suggested_patch"]["ops"],
			[{"op": "update_node_config", "node_id": "send", "config": {"input": None}}],
		)

	def test_missing_variable_without_exact_match_has_no_fix(self):
		result = diagnosis.diagnose(_failed_run("Unknown variable 'nothing_here'."), [], GRAPH)
		self.assertEqual(result["cause_code"], diagnosis.MISSING_VARIABLE)
		self.assertEqual(result["suggested_patch"], {"ops": []})

	def test_missing_variable_matching_two_values_is_not_guessed(self):
		graph = {"nodes": [{"id": "n", "type": "tool.call", "config": {"a": "{who}", "b": "{who} again"}}]}
		result = diagnosis.diagnose(_failed_run("Unknown variable 'who'.", node="n"), [], graph)
		self.assertEqual(result["suggested_patch"], {"ops": []})

	def test_missing_variable_only_matches_whole_word(self):
		graph = {"nodes": [{"id": "n", "type": "tool.call", "config": {"a": "{who}", "b": "{whom} here"}}]}
		result = diagnosis.diagnose(_failed_run("Unknown variable 'who'.", node="n"), [], graph)
		self.assertEqual(
			result["suggested_patch"]["ops"],
			[{"op": "update_node_config", "node_id": "n", "config": {"a": None}}],
		)

	def test_bare_number_is_not_a_provider_error(self):
		self.assertEqual(diagnosis.classify("Loaded 500 rows then stopped")[0], diagnosis.UNKNOWN)
		self.assertEqual(diagnosis.classify("HTTP 503 from upstream")[0], diagnosis.PROVIDER_ERROR)

	def test_approval_timeout_has_no_automatic_fix(self):
		text = 'No one answered "Approve refund" in time, so the run was stopped.'
		result = diagnosis.diagnose(_failed_run(text, node="cond"), [], GRAPH)
		self.assertEqual(result["cause_code"], diagnosis.APPROVAL_TIMEOUT)
		self.assertEqual(result["suggested_patch"], {"ops": []})
		self.assertIn("Check amount", result["explanation"])

	def test_unknown_cause_is_explicit_and_low_confidence(self):
		result = diagnosis.diagnose(_failed_run("weird"), [], GRAPH)
		self.assertEqual(result["cause_code"], diagnosis.UNKNOWN)
		self.assertEqual(result["confidence"], "low")
		self.assertEqual(result["suggested_patch"], {"ops": []})

	def test_missing_graph_does_not_crash(self):
		result = diagnosis.diagnose(_failed_run("Unknown variable 'x'."), [], None)
		self.assertEqual(result["suggested_patch"], {"ops": []})

	def test_long_error_text_is_truncated_in_evidence(self):
		result = diagnosis.diagnose(_failed_run("provider " + "x" * 900), [], GRAPH)
		self.assertLessEqual(len(result["evidence"][0]["text"]), diagnosis.TEXT_LIMIT)
