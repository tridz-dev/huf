"""Decision Call detail/list report one reading of an answer, with provenance, per deployment."""

from __future__ import annotations

import json

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision import api
from huf.ai.decision.api.read import _reported_confidence, _stored_answers
from huf.ai.decision.tests._second_deployment import (
	ensure_second_fake_deployment,
	remove_second_fake_deployment,
)
from huf.ai.decision.tests.test_api import DecisionAPITestBase


class TestStoredAnswerHelpers(FrappeTestCase):
	def test_confidence_is_none_when_no_answer_reports_one(self):
		answers = _stored_answers(json.dumps({"q": {"kind": "select", "value": "a", "confidence": None}}))
		self.assertIsNone(_reported_confidence(answers))

	def test_confidence_is_the_lowest_reported(self):
		raw = json.dumps({"a": {"value": 1, "confidence": 0.9}, "b": {"value": 2, "confidence": 0.4}})
		self.assertEqual(_reported_confidence(_stored_answers(raw)), 0.4)

	def test_bare_stored_values_have_unknown_confidence(self):
		answers = _stored_answers('{"is_urgent":0.5}')
		self.assertEqual(answers[0]["value"], 0.5)
		self.assertIsNone(_reported_confidence(answers))

	def test_malformed_json_gives_no_answers(self):
		self.assertEqual(_stored_answers("{not json"), [])


class TestCallPresentation(DecisionAPITestBase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.second = ensure_second_fake_deployment(cls.decision_model.name)

	@classmethod
	def tearDownClass(cls):
		for name in frappe.get_all("Decision Call", filters={"decision_model": cls.decision_model.name}, pluck="name"):
			frappe.delete_doc("Decision Call", name, ignore_permissions=True, ignore_missing=True, force=True)
		remove_second_fake_deployment(cls.second)
		super().tearDownClass()

	def test_detail_has_answers_and_reported_confidence(self):
		call = self._run_a_call(user=self.run_only_user)["decision_call"]
		frappe.set_user(self.run_only_user)
		data = api.get_decision_call(call)
		self.assertTrue(data["answers"])
		self.assertEqual(data["confidence"], _reported_confidence(data["answers"]))
		self.assertTrue(data["started_at"])
		self.assertNotIn("answer_json", data)

	def test_list_rows_carry_the_confidence_the_backend_reported(self):
		call = self._run_a_call(user=self.run_only_user)["decision_call"]
		frappe.set_user(self.run_only_user)
		rows = api.list_decision_calls(filters={"policy": self.policy.name})["rows"]
		row = next(r for r in rows if r["name"] == call)
		detail = api.get_decision_call(call)
		# The row reports what the model reported (persisted with each answer), never a stored 0.
		self.assertEqual(row["confidence"], _reported_confidence(detail["answers"]))
		self.assertNotEqual(row["confidence"], 0)
		self.assertEqual(row["confidence"], detail["confidence"])

	def test_two_deployments_record_different_provenance(self):
		frappe.set_user("Administrator")
		seen = set()
		for deployment in (self.deployment.name, self.second["deployment"]):
			result = api.run_decision(
				policy=self.policy.name,
				state=json.dumps({"x": 1}),
				origin_type="Playground",
				pinned_deployment=deployment,
			)
			self.assertEqual(result["status"], "success")
			self._decision_call_names.append(result["decision_call"])
			detail = api.get_decision_call(result["decision_call"])
			self.assertTrue(detail["resolved_deployment"])
			seen.add(detail["resolved_deployment"])
			self.assertTrue(detail["resolved_provider"])
		self.assertEqual(len(seen), 2)
