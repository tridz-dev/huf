"""Playground edge and error-path tests for the Console prompt API.

Complements ``test_console_api.py``. No network, no DB, no LLM: the completion
helpers, capability check and ``frappe.db.exists`` are patched.
"""

import json
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai import console_api

_USAGE = {"response": "ok", "input_tokens": 1, "output_tokens": 1, "cost": 0.0}


def _throw(msg, exc=None, *args, **kwargs):
	"""Stand-in for ``frappe.throw`` that needs no bound site (real one reads frappe.local)."""
	raise (exc or frappe.ValidationError)(msg)


def _patch_site_free(case):
	"""Swap the module's ``frappe`` for a stub (real frappe.db/session need a bound site)."""
	fake = MagicMock()
	fake.ValidationError = frappe.ValidationError
	fake.PermissionError = frappe.PermissionError
	fake.throw.side_effect = _throw
	fake.db.exists.return_value = True
	fake.get_traceback.return_value = ""
	for target, kwargs in (
		("huf.ai.console_api.frappe", {"new": fake}),
		("huf.ai.console_api.has_capability", {"return_value": True}),
		("huf.ai.console_api._", {"side_effect": lambda m: m}),
	):
		p = patch(target, **kwargs)
		p.start()
		case.addCleanup(p.stop)


class _RunBase(unittest.TestCase):
	def setUp(self):
		_patch_site_free(self)
		p = patch("huf.ai.console_api._simple_completion_with_usage_sync", return_value=dict(_USAGE))
		self.completion = p.start()
		self.addCleanup(p.stop)

	def run_prompt(self, **kwargs):
		return console_api.run_prompt_sync("OpenAI", "gpt-4o", "Say hi", **kwargs)


class TestRunPromptParamBounds(_RunBase):
	"""F11: temperature must be in [0, 2] and max_tokens in [1, 200000]; None/blank use defaults."""

	def test_rejects_non_numeric_temperature(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_prompt(temperature="hot")

	def test_rejects_negative_temperature(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_prompt(temperature=-0.1)

	def test_rejects_temperature_above_2(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_prompt(temperature=2.1)

	def test_rejects_zero_max_tokens(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_prompt(max_tokens=0)

	def test_rejects_negative_max_tokens(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_prompt(max_tokens=-5)

	def test_rejects_huge_max_tokens(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_prompt(max_tokens=10**9)

	def test_accepts_bounds(self):
		for temperature, max_tokens in ((0, 1), (2, 1), (2.0, 32000)):
			self.completion.reset_mock()
			self.run_prompt(temperature=temperature, max_tokens=max_tokens)
			kwargs = self.completion.call_args.kwargs
			self.assertEqual(kwargs["temperature"], float(temperature))
			self.assertEqual(kwargs["max_tokens"], max_tokens)

	def test_blank_params_use_defaults(self):
		self.run_prompt(temperature="", max_tokens="")
		kwargs = self.completion.call_args.kwargs
		self.assertIsNone(kwargs["temperature"])
		self.assertIsNone(kwargs["max_tokens"])

	def test_none_params_not_validated_and_passed_as_none(self):
		self.run_prompt()
		kwargs = self.completion.call_args.kwargs
		self.assertIsNone(kwargs["temperature"])
		self.assertIsNone(kwargs["max_tokens"])

	def test_string_params_coerced(self):
		self.run_prompt(temperature="0.7", max_tokens="256")
		kwargs = self.completion.call_args.kwargs
		self.assertEqual(kwargs["temperature"], 0.7)
		self.assertIsInstance(kwargs["temperature"], float)
		self.assertEqual(kwargs["max_tokens"], 256)
		self.assertIsInstance(kwargs["max_tokens"], int)

	def test_zero_temperature_is_kept_not_treated_as_missing(self):
		self.run_prompt(temperature=0)
		self.assertEqual(self.completion.call_args.kwargs["temperature"], 0.0)


class TestRunPromptErrors(_RunBase):
	def test_provider_exception_raises_generic_message_without_secret(self):
		secret = "sk-live-SUPERSECRET123"
		self.completion.side_effect = RuntimeError(f"401 invalid api key {secret}")
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.run_prompt()
		message = str(ctx.exception)
		self.assertNotIn(secret, message)
		self.assertNotIn("401", message)
		self.assertIn("Run failed", message)

	def test_missing_provider_record_rejected_before_completion(self):
		with patch("huf.ai.console_api.frappe.db.exists", side_effect=lambda dt, _n: dt != "AI Provider"):
			with self.assertRaises(frappe.ValidationError):
				self.run_prompt()
		self.completion.assert_not_called()

	def test_missing_model_record_rejected_before_completion(self):
		with patch("huf.ai.console_api.frappe.db.exists", side_effect=lambda dt, _n: dt != "AI Model"):
			with self.assertRaises(frappe.ValidationError):
				self.run_prompt()
		self.completion.assert_not_called()

	def test_whitespace_prompt_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			console_api.run_prompt_sync("OpenAI", "gpt-4o", "   \n")
		self.completion.assert_not_called()

	def test_none_result_yields_empty_response_and_zero_telemetry(self):
		self.completion.return_value = None
		result = self.run_prompt()
		self.assertEqual(result["response"], "")
		self.assertEqual(result["input_tokens"], 0)
		self.assertEqual(result["output_tokens"], 0)
		self.assertEqual(result["cost"], 0.0)

	def test_permission_denied(self):
		with patch("huf.ai.console_api.has_capability", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				self.run_prompt()
		self.completion.assert_not_called()


class _HelperBase(unittest.TestCase):
	def setUp(self):
		_patch_site_free(self)
		p = patch("huf.ai.console_api._get_console_model_config", return_value=("OpenAI", "gpt-4o"))
		self.config = p.start()
		self.addCleanup(p.stop)
		p = patch("huf.ai.console_api._simple_completion_sync")
		self.completion = p.start()
		self.addCleanup(p.stop)


class TestImprovePrompt(_HelperBase):
	def test_returns_cleaned_prompt(self):
		self.completion.return_value = "  Better prompt.\n"
		self.assertEqual(console_api.improve_prompt("old prompt"), {"prompt": "Better prompt."})

	def test_empty_prompt_raises(self):
		for value in ("", "   ", None):
			with self.assertRaises(frappe.ValidationError):
				console_api.improve_prompt(value)
		self.completion.assert_not_called()

	def test_no_provider_raises(self):
		self.config.return_value = (None, None)
		with self.assertRaises(frappe.ValidationError):
			console_api.improve_prompt("old prompt")
		self.completion.assert_not_called()

	def test_missing_capability_raises(self):
		with patch("huf.ai.console_api.has_capability", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				console_api.improve_prompt("old prompt")
		self.completion.assert_not_called()

	def test_instruction_and_prompt_passed_into_messages(self):
		self.completion.return_value = "x"
		console_api.improve_prompt("  my original  ", instruction="  be concise ")
		provider, model, messages = self.completion.call_args.args
		self.assertEqual((provider, model), ("OpenAI", "gpt-4o"))
		content = messages[0]["content"]
		self.assertIn("Improvement goal: be concise", content)
		self.assertIn("Original prompt:\nmy original", content)

	def test_blank_instruction_omitted(self):
		self.completion.return_value = "x"
		console_api.improve_prompt("p", instruction="   ")
		self.assertNotIn("Improvement goal", self.completion.call_args.args[2][0]["content"])

	def test_explicit_provider_model_skip_default_config(self):
		self.completion.return_value = "x"
		console_api.improve_prompt("p", provider="Anthropic", model="claude")
		self.config.assert_not_called()
		self.assertEqual(self.completion.call_args.args[:2], ("Anthropic", "claude"))

	def test_unknown_explicit_provider_raises(self):
		with patch("huf.ai.console_api.frappe.db.exists", return_value=False):
			with self.assertRaises(frappe.ValidationError):
				console_api.improve_prompt("p", provider="Nope", model="m")
		self.completion.assert_not_called()

	def test_provider_exception_generic_message_without_secret(self):
		self.completion.side_effect = RuntimeError("bad key sk-SECRET-999")
		with self.assertRaises(frappe.ValidationError) as ctx:
			console_api.improve_prompt("p")
		self.assertNotIn("sk-SECRET-999", str(ctx.exception))

	def test_empty_completion_raises(self):
		for empty in ("", None):
			self.completion.return_value = empty
			with self.assertRaises(frappe.ValidationError):
				console_api.improve_prompt("p")


class TestEvaluateRunErrors(_HelperBase):
	def test_unparsable_json_falls_back_to_failed_result(self):
		self.completion.return_value = "definitely not json"
		result = console_api.evaluate_run("resp", "crit")
		self.assertIs(result["passed"], False)
		self.assertEqual(result["score"], 0.0)
		self.assertTrue(result["reasoning"])

	def test_non_object_json_falls_back_to_failed_result(self):
		self.completion.return_value = json.dumps([1, 2])
		result = console_api.evaluate_run("resp", "crit")
		self.assertEqual((result["passed"], result["score"]), (False, 0.0))

	def test_non_numeric_score_falls_back_from_passed(self):
		self.completion.return_value = json.dumps({"passed": True, "score": "high", "reasoning": "ok"})
		self.assertEqual(console_api.evaluate_run("resp", "crit")["score"], 100.0)
		self.completion.return_value = json.dumps({"passed": False, "reasoning": "no"})
		self.assertEqual(console_api.evaluate_run("resp", "crit")["score"], 0.0)

	def test_score_clamped_to_0_100(self):
		self.completion.return_value = json.dumps({"passed": True, "score": 250, "reasoning": "r"})
		self.assertEqual(console_api.evaluate_run("resp", "crit")["score"], 100.0)
		self.completion.return_value = json.dumps({"passed": False, "score": -40, "reasoning": "r"})
		self.assertEqual(console_api.evaluate_run("resp", "crit")["score"], 0.0)

	def test_missing_reasoning_defaulted(self):
		self.completion.return_value = json.dumps({"passed": True, "score": 90})
		self.assertEqual(console_api.evaluate_run("resp", "crit")["reasoning"], "No reasoning provided.")

	def test_provider_error_generic_message_without_secret(self):
		self.completion.side_effect = RuntimeError("quota sk-SECRET-777")
		with self.assertRaises(frappe.ValidationError) as ctx:
			console_api.evaluate_run("resp", "crit")
		self.assertNotIn("sk-SECRET-777", str(ctx.exception))

	def test_empty_completion_raises(self):
		self.completion.return_value = ""
		with self.assertRaises(frappe.ValidationError):
			console_api.evaluate_run("resp", "crit")

	def test_no_provider_raises(self):
		self.config.return_value = (None, None)
		with self.assertRaises(frappe.ValidationError):
			console_api.evaluate_run("resp", "crit")

	def test_missing_capability_raises(self):
		with patch("huf.ai.console_api.has_capability", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				console_api.evaluate_run("resp", "crit")


if __name__ == "__main__":
	unittest.main()
