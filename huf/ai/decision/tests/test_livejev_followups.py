"""Live-Jev follow-ups: provider error summaries, call id in REST errors, provider cost, seeded default model."""

from __future__ import annotations

import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from huf.ai.decision.backends.jev import SystemOneBackend, opencode_zen_transport_from_env
from huf.ai.decision.runtime import DecisionRuntime
from huf.ai.decision.telemetry import make_decision_call
from huf.ai.decision.tests.test_jev_backend import FIXTURE_IDENTITY
from huf.ai.decision.transports.error_summary import MAX_SUMMARY_CHARS, summarize_http_error
from huf.ai.decision.types import (
	CandidateSource,
	DecisionPolicy,
	DecisionRequest,
	DecisionStatus,
	Question,
	QuestionKind,
	StateBinding,
)
from huf.api.v1.endpoints.decision_errors import DecisionFailedError, DeploymentUnavailableError, run_failure
from huf.api.v1.errors import error_response

KEY = "sk-live-0123456789abcdef0123456789abcdef"


def _request():
	policy = DecisionPolicy(
		policy_id="p",
		questions=(Question("urgent", QuestionKind.JUDGE, "Urgent?"),),
		state_bindings=(StateBinding("request", "$"),),
	)
	return DecisionRequest(policy=policy, state="s", candidate_source=CandidateSource.POLICY_OPTIONS)


def _evaluate(transport):
	return DecisionRuntime().evaluate(_request(), SystemOneBackend(transport=transport, identity=FIXTURE_IDENTITY))


class TestErrorSummary(unittest.TestCase):
	def test_keeps_status_and_provider_message(self):
		raw = json.dumps({"error": {"message": "Unknown model jev-9"}}).encode()
		self.assertEqual(summarize_http_error(400, raw), "HTTP 400: Unknown model jev-9")

	def test_masks_keys_and_request_header_values(self):
		raw = json.dumps({"message": f"bad key {KEY} sent as Bearer abc.def-ghi"}).encode()
		summary = summarize_http_error(401, raw, {"Authorization": f"Bearer {KEY}"})
		self.assertNotIn(KEY, summary)
		self.assertNotIn("abc.def-ghi", summary)

	def test_truncates_and_tolerates_garbage(self):
		self.assertLessEqual(len(summarize_http_error(422, json.dumps({"message": "x " * 900}).encode())), MAX_SUMMARY_CHARS)
		self.assertEqual(summarize_http_error(500, b"\xff\xfe"), "HTTP 500: ��")
		self.assertEqual(summarize_http_error(502, b""), "HTTP 502")


class TestProviderErrorDetail(unittest.TestCase):
	def test_4xx_summary_reaches_the_failed_response(self):
		response = _evaluate(lambda payload: (400, {"error_summary": "HTTP 400: Unknown model jev-9"}))
		self.assertEqual(response.status, DecisionStatus.INVALID_RESPONSE)
		self.assertEqual(response.error_detail, "HTTP 400: Unknown model jev-9")

	def test_summary_is_bounded(self):
		response = _evaluate(lambda payload: (400, {"error_summary": "x" * 5000}))
		self.assertLessEqual(len(response.error_detail), MAX_SUMMARY_CHARS)

	def test_failure_without_summary_has_no_detail(self):
		self.assertIsNone(_evaluate(lambda payload: (503, {})).error_detail)

	def test_env_transport_returns_summary_for_http_errors(self):
		body = json.dumps({"error": {"message": f"nope {KEY}"}}).encode()

		def opener(request, timeout):
			raise HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(body))

		status, result = opencode_zen_transport_from_env(api_key=KEY, opener=opener)({"model": "m"})
		self.assertEqual(status, 400)
		self.assertTrue(result["error_summary"].startswith("HTTP 400: nope"))
		self.assertNotIn(KEY, result["error_summary"])


class TestRestFailureEnvelope(unittest.TestCase):
	def _result(self, status, **response):
		return {"status": status, "decision_call": "CALL-1", "fallback_action": None, "response": response}

	def test_provider_failure_names_call_and_provider_error(self):
		error = run_failure(self._result("invalid_response", error_code="DECISION_INVALID_RESPONSE", error_detail="HTTP 400: Unknown model"))
		self.assertIsInstance(error, DeploymentUnavailableError)
		self.assertIn("CALL-1", error.message)
		envelope = error_response(error, "req-1")["error"]
		self.assertEqual(envelope["details"]["decision_call"], "CALL-1")
		self.assertEqual(envelope["details"]["provider_error"], "HTTP 400: Unknown model")
		self.assertEqual(envelope["details"]["status"], "invalid_response")

	def test_failed_run_keeps_call_id(self):
		error = run_failure(self._result("failed", error_code="DECISION_FAILED"))
		self.assertIsInstance(error, DecisionFailedError)
		self.assertEqual(error_response(error)["error"]["details"]["decision_call"], "CALL-1")

	def test_success_and_fallback_are_not_errors(self):
		self.assertIsNone(run_failure(self._result("success")))
		result = self._result("unavailable")
		result["fallback_action"] = "skip"
		self.assertIsNone(run_failure(result))

	def test_errors_without_details_keep_the_old_envelope(self):
		self.assertNotIn("details", error_response(DeploymentUnavailableError("x"))["error"])


class TestProviderCost(unittest.TestCase):
	def _success(self, usage):
		answers = {"urgent": {"type": "noul", "noul": 0.9}}
		return _evaluate(lambda payload: (200, {"answers": answers, "usage": usage}))

	def test_zero_cost_is_recorded_as_provider_reported(self):
		response = self._success({"input_tokens": 10, "output_tokens": 2, "cost": 0})
		self.assertEqual(response.usage.measured_cost, 0.0)
		self.assertEqual(response.usage.cost_source, "provider_reported")

	def test_positive_cost(self):
		self.assertEqual(self._success({"cost": 0.0042}).usage.measured_cost, 0.0042)

	def test_missing_or_invalid_cost_stays_unknown(self):
		for usage in ({}, {"cost": None}, {"cost": "free"}, {"cost": -1}, {"cost": True}):
			with self.subTest(usage=usage):
				response = self._success(usage)
				self.assertIsNone(response.usage.measured_cost)
				self.assertIsNone(response.usage.cost_source)

	def test_cost_is_persisted_on_the_decision_call(self):
		from huf.ai.decision.persistence import make_frappe_telemetry_sink

		response = self._success({"input_tokens": 10, "output_tokens": 2, "cost": 0})
		rows = []
		frappe = SimpleNamespace(get_doc=lambda values: SimpleNamespace(insert=lambda **kw: rows.append(values)))
		make_frappe_telemetry_sink(frappe_module=frappe)(make_decision_call(_request(), response, state_hash=None))
		self.assertEqual(rows[0]["cost"], 0.0)
		self.assertEqual(rows[0]["cost_source"], "provider_reported")


class TestSeededDefaultModel(unittest.TestCase):
	def test_patch_is_a_noop_on_sites_without_the_seed(self):
		from huf.ai.decision.seeds import default_model

		with patch("frappe.db.exists", return_value=False), patch("frappe.db.set_value") as set_value:
			self.assertEqual(default_model.fill_seeded_policy_default_model(), [])
		set_value.assert_not_called()

	def test_fills_only_blank_seeded_policies(self):
		from huf.ai.decision.seeds import default_model

		rows = {
			"demo-route-ticket": SimpleNamespace(name="demo-route-ticket", default_model=None),
			"Support Urgency": SimpleNamespace(name="Support Urgency", default_model="other-model"),
		}
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.db.get_value", side_effect=lambda dt, filters, *a, **k: rows.get(filters["policy_name"])),
			patch("frappe.db.set_value") as set_value,
		):
			changed = default_model.fill_seeded_policy_default_model()
		self.assertEqual(changed, ["demo-route-ticket"])
		set_value.assert_called_once_with(
			"Decision Policy", "demo-route-ticket", "default_model", "jev-1-13", update_modified=False
		)

	def test_running_the_patch_twice_changes_nothing_the_second_time(self):
		from huf.ai.decision.seeds import default_model

		state = {"value": None}
		row = lambda: SimpleNamespace(name="demo-route-ticket", default_model=state["value"])  # noqa: E731

		def get_value(doctype, filters, *args, **kwargs):
			return row() if filters["policy_name"] == "demo-route-ticket" else None

		def set_value(doctype, name, field, value, **kwargs):
			state["value"] = value

		with patch("frappe.db.exists", return_value=True), patch("frappe.db.get_value", side_effect=get_value), patch(
			"frappe.db.set_value", side_effect=set_value
		):
			self.assertEqual(default_model.fill_seeded_policy_default_model(), ["demo-route-ticket"])
			self.assertEqual(default_model.fill_seeded_policy_default_model(), [])

	def test_missing_default_model_message_is_actionable(self):
		from huf.ai.decision import service

		policy = MagicMock(enabled=1, current_version="v1", default_model=None)
		policy.name = "demo-route-ticket"
		version = MagicMock(policy="demo-route-ticket", status="Published", default_model=None)
		version.name = "v1"
		version.definition_json = json.dumps(
			{"policy_id": "p", "questions": [{"id": "u", "kind": "judge", "instructions": "Urgent?"}]}
		)
		docs = {"Decision Policy": policy, "Decision Version": version}
		with patch("frappe.get_doc", side_effect=lambda doctype, name=None: docs.get(doctype, version)):
			with self.assertRaises(ValueError) as caught:
				service._resolve_policy(
					policy="demo-route-ticket", definition=None, decision_model=None, policy_version=None
				)
		message = str(caught.exception)
		self.assertIn("demo-route-ticket", message)
		self.assertIn("Default Model", message)
		self.assertNotIn("none was given", message)


class TestCapabilityPatchSafety(unittest.TestCase):
	def _run(self, exists, get_value):
		from huf.patches.v1 import jev_probability_confidence_capabilities as patch_module

		with patch("frappe.db.exists", side_effect=exists), patch(
			"frappe.db.get_value", side_effect=get_value
		), patch("frappe.db.set_value") as set_value:
			patch_module.execute()
			patch_module.execute()
		return set_value

	def test_sites_without_the_seed_are_untouched(self):
		set_value = self._run(lambda *a, **k: False, lambda *a, **k: None)
		set_value.assert_not_called()

	def test_already_declared_capabilities_are_not_rewritten(self):
		def get_value(doctype, name, field, **kwargs):
			if doctype == "Decision Model Family":
				return '{"probabilities": true}'
			return SimpleNamespace(supports_probabilities=1, supports_confidence=0)

		set_value = self._run(lambda *a, **k: True, get_value)
		set_value.assert_not_called()

	def test_seeded_defaults_are_repaired_once(self):
		state = {"family": None, "flags": SimpleNamespace(supports_probabilities=0, supports_confidence=0)}

		def get_value(doctype, name, field, **kwargs):
			return state["family"] if doctype == "Decision Model Family" else state["flags"]

		def set_value(doctype, name, field, value=None, **kwargs):
			if doctype == "Decision Model Family":
				state["family"] = value
			else:
				state["flags"] = SimpleNamespace(supports_probabilities=1, supports_confidence=1)

		from huf.patches.v1 import jev_probability_confidence_capabilities as patch_module

		with patch("frappe.db.exists", return_value=True), patch("frappe.db.get_value", side_effect=get_value), patch(
			"frappe.db.set_value", side_effect=set_value
		) as writes:
			patch_module.execute()
			first = writes.call_count
			patch_module.execute()
		self.assertEqual(first, 2)
		self.assertEqual(writes.call_count, 2)


if __name__ == "__main__":
	unittest.main()
