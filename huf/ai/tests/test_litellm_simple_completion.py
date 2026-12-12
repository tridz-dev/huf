# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Unit tests for ``huf.ai.providers.structured_output.complete_structured_json``."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

if "frappe" not in sys.modules:
	sys.modules["frappe"] = MagicMock()
for _mod_name in ("frappe.utils",):
	if _mod_name not in sys.modules:
		sys.modules[_mod_name] = MagicMock()

from litellm.exceptions import BadRequestError  # noqa: E402

from huf.ai.providers import structured_output  # noqa: E402


def _fake_response(content: str = '{"ok": true}', prompt_tokens: int = 10, completion_tokens: int = 5):
	return SimpleNamespace(
		choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
		usage=SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
	)


def _fake_provider_doc():
	doc = MagicMock()
	doc.get = lambda k, d=None: {"provider_brand": "OpenAI", "timeout": 30}.get(k, d)
	return doc


class TestStructuredOutput(unittest.TestCase):
	def test_passes_response_format_and_cleans_up_env(self):
		rf = {
			"type": "json_schema",
			"json_schema": {
				"name": "extract",
				"strict": True,
				"schema": {"type": "object", "properties": {"name": {"type": "string"}}},
			},
		}
		completion_mock = MagicMock(return_value=_fake_response('{"name": "Ada"}'))
		os.environ.pop("OPENAI_API_KEY", None)
		with (
			patch.object(structured_output, "_router_llm_ai_block", return_value=None),
			patch.object(structured_output.frappe, "get_doc", return_value=_fake_provider_doc()),
			patch.object(structured_output, "_resolve_api_key", return_value="sk-test"),
			patch.object(structured_output, "_normalize_model_name", return_value="openai/gpt-4o-mini"),
			patch.object(structured_output, "_resolve_api_base", return_value=None),
			patch.object(structured_output, "_setup_api_key", return_value="OPENAI_API_KEY"),
			patch.object(structured_output, "calculate_cost", return_value=(0.002, "litellm")),
			patch.object(structured_output.litellm, "completion", completion_mock),
		):
			os.environ["OPENAI_API_KEY"] = "sk-test"
			res = structured_output.complete_structured_json(
				model="gpt-4o-mini",
				provider="OpenAI",
				messages=[{"role": "user", "content": "Extract Ada"}],
				response_format=rf,
			)

		self.assertTrue(res["ok"])
		self.assertEqual(res["response"], '{"name": "Ada"}')
		self.assertEqual(completion_mock.call_args.kwargs["response_format"], rf)
		self.assertNotIn("OPENAI_API_KEY", os.environ)

	def test_response_format_rejection_retries_without_rf_and_appends_json_instruction(self):
		calls = []

		def _side_effect(**kwargs):
			calls.append(kwargs)
			if len(calls) == 1:
				raise BadRequestError(
					message="response_format is not supported by this model",
					model="openai/gpt-4o-mini",
					llm_provider="openai",
				)
			return _fake_response('{"name": "Ada"}')

		orig_messages = [{"role": "user", "content": "Extract Ada"}]
		with (
			patch.object(structured_output, "_router_llm_ai_block", return_value=None),
			patch.object(structured_output.frappe, "get_doc", return_value=_fake_provider_doc()),
			patch.object(structured_output, "_resolve_api_key", return_value="sk-test"),
			patch.object(structured_output, "_normalize_model_name", return_value="openai/gpt-4o-mini"),
			patch.object(structured_output, "_resolve_api_base", return_value=None),
			patch.object(structured_output, "_setup_api_key", return_value=None),
			patch.object(structured_output, "calculate_cost", return_value=(0.002, "litellm")),
			patch.object(structured_output.litellm, "completion", side_effect=_side_effect),
		):
			res = structured_output.complete_structured_json(
				model="gpt-4o-mini",
				provider="OpenAI",
				messages=orig_messages,
				response_format={"type": "json_object"},
			)

		self.assertTrue(res["ok"])
		self.assertEqual(len(calls), 2)
		self.assertIn("response_format", calls[0])
		self.assertNotIn("response_format", calls[1])
		self.assertEqual(len(orig_messages), 1)
		self.assertEqual(len(calls[1]["messages"]), 2)
		self.assertIn("JSON", calls[1]["messages"][-1]["content"])

	def test_ai_disabled_blocks_before_provider_call(self):
		with patch.object(
			structured_output,
			"_router_llm_ai_block",
			return_value={"status": "failed", "reason_code": "ai_disabled", "error": "AI off"},
		):
			res = structured_output.complete_structured_json(
				model="gpt-4o-mini",
				provider="OpenAI",
				messages=[{"role": "user", "content": "hi"}],
			)
		self.assertFalse(res["ok"])
		self.assertEqual(res["reason_code"], "ai_disabled")

	def test_test_provider_uses_stub_provider(self):
		with patch.object(structured_output, "_router_llm_ai_block", return_value=None):
			res = structured_output.complete_structured_json(
				model="gpt-4o-mini",
				provider="test_provider",
				messages=[{"role": "user", "content": "Extract"}],
			)
		self.assertTrue(res["ok"])
		self.assertTrue(res["response"])

	def test_updates_run_budget_spend_on_success(self):
		budget = SimpleNamespace(spend_so_far_usd=0.25, spend_cap_usd=10.0)
		run_ctx = SimpleNamespace(budget=budget, agent=None)
		with (
			patch.object(structured_output, "_router_llm_ai_block", return_value=None),
			patch.object(structured_output.frappe, "get_doc", return_value=_fake_provider_doc()),
			patch.object(structured_output, "_resolve_api_key", return_value="sk-test"),
			patch.object(structured_output, "_normalize_model_name", return_value="openai/gpt-4o-mini"),
			patch.object(structured_output, "_resolve_api_base", return_value=None),
			patch.object(structured_output, "_setup_api_key", return_value=None),
			patch.object(structured_output, "calculate_cost", return_value=(0.005, "litellm")),
			patch.object(structured_output.litellm, "completion", return_value=_fake_response()),
		):
			res = structured_output.complete_structured_json(
				model="gpt-4o-mini",
				provider="OpenAI",
				messages=[{"role": "user", "content": "hi"}],
				run_ctx=run_ctx,
			)
		self.assertTrue(res["ok"])
		self.assertAlmostEqual(budget.spend_so_far_usd, 0.255, places=6)

	def test_cleans_up_env_when_completion_raises(self):
		os.environ.pop("OPENAI_API_KEY", None)

		def _setup(provider_name, api_key, completion_kwargs):
			os.environ["OPENAI_API_KEY"] = "sk-leak"
			return "OPENAI_API_KEY"

		with (
			patch.object(structured_output, "_router_llm_ai_block", return_value=None),
			patch.object(structured_output.frappe, "get_doc", return_value=_fake_provider_doc()),
			patch.object(structured_output, "_resolve_api_key", return_value="sk-test"),
			patch.object(structured_output, "_normalize_model_name", return_value="openai/gpt-4o-mini"),
			patch.object(structured_output, "_resolve_api_base", return_value=None),
			patch.object(structured_output, "_setup_api_key", side_effect=_setup),
			patch.object(structured_output.litellm, "completion", side_effect=RuntimeError("boom")),
		):
			res = structured_output.complete_structured_json(
				model="gpt-4o-mini",
				provider="OpenAI",
				messages=[{"role": "user", "content": "hi"}],
			)
		self.assertFalse(res["ok"])
		self.assertEqual(res["reason_code"], "llm_error")
		self.assertNotIn("OPENAI_API_KEY", os.environ)


if __name__ == "__main__":
	unittest.main()
