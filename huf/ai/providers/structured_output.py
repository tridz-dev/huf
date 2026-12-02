# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Sync structured-JSON completion helper wrapping ``litellm.completion``.

Keeps ``huf/ai/providers/litellm.py`` untouched (baseline-capped) while reusing
its provider key/base/normalization/cost helpers, ``stub_provider`` for
``test_provider``, ``assert_ai_enabled`` + ``RunBudget`` enforcement, and
``finally`` cleanup of any process-global ``os.environ`` key written for the call.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

import frappe
import litellm
from litellm.exceptions import BadRequestError

from huf.ai.flow.engine_parts.router_llm import _router_llm_ai_block
from huf.ai.providers.litellm import (
	_BOOT_ENV,
	_drop_sampling_params_if_rejected,
	_normalize_model_name,
	_provider_timeout,
	_resolve_api_base,
	_resolve_api_key,
	_setup_api_key,
	calculate_cost,
)

_RF_REJECTION_TOKENS = (
	"response_format",
	"json_schema",
	"json_object",
	"structured output",
	"json mode",
	"not supported",
	"unsupported",
	"invalid parameter",
)


def _is_rf_rejection(exc: Exception) -> bool:
	msg = str(exc).lower()
	return any(tok in msg for tok in _RF_REJECTION_TOKENS)


def _append_json_instruction(messages: list[Any], response_format: dict[str, Any] | None) -> list[Any]:
	out = list(messages or [])
	schema_hint = ""
	if isinstance(response_format, dict):
		json_schema = response_format.get("json_schema")
		if isinstance(json_schema, dict) and isinstance(json_schema.get("schema"), dict):
			schema_hint = f"\nExpected JSON Schema:\n{json.dumps(json_schema['schema'])}"
	out.append(
		{
			"role": "user",
			"content": (
				"Return ONLY a valid JSON object matching the requested schema. "
				"Do not include markdown fences or extra commentary." + schema_hint
			),
		}
	)
	return out


def _restore_env_var(env_var_name: str | None) -> None:
	if not env_var_name:
		return
	boot_value = _BOOT_ENV.get(env_var_name)
	if boot_value is not None:
		os.environ[env_var_name] = boot_value
	elif env_var_name in os.environ:
		del os.environ[env_var_name]


def _run_stub_provider(messages: list[dict[str, Any]], provider: str, model: str) -> dict[str, Any]:
	from huf.ai.providers import stub_provider

	prompt_text = "\n".join(str(m.get("content") or "") for m in (messages or []))
	scenario = stub_provider._extract_scenario(prompt_text)
	if scenario is None:
		stub_res = stub_provider._run_test_structured_output(None, prompt_text, provider, model)
	else:
		stub_res = asyncio.run(stub_provider.run(None, prompt_text, provider, model))
	usage = getattr(stub_res, "usage", None) or {}
	return {
		"ok": True,
		"response": getattr(stub_res, "final_output", "") or "",
		"input_tokens": int(usage.get("input_tokens", 0) or 0),
		"output_tokens": int(usage.get("output_tokens", 0) or 0),
		"cost": float(getattr(stub_res, "cost", 0.0) or 0.0),
	}


def complete_structured_json(
	*,
	model: str,
	provider: str,
	messages: list[dict[str, Any]],
	response_format: dict[str, Any] | None = None,
	temperature: float | None = None,
	max_tokens: int | None = None,
	run_ctx: Any = None,
) -> dict[str, Any]:
	"""Run a single structured-JSON completion with budget/kill-switch checks and env cleanup."""

	if block := _router_llm_ai_block(run_ctx):
		return {
			"ok": False,
			"error": block["error"],
			"reason_code": block["reason_code"],
			"response": "",
			"input_tokens": 0,
			"output_tokens": 0,
			"cost": 0.0,
		}

	if provider and provider.lower() == "test_provider":
		try:
			return _run_stub_provider(messages, provider, model)
		except Exception as exc:  # boundary exception handler: stub provider errors
			return {
				"ok": False,
				"error": str(exc),
				"reason_code": "llm_error",
				"response": "",
				"input_tokens": 0,
				"output_tokens": 0,
				"cost": 0.0,
			}

	env_var_set: str | None = None
	try:
		litellm.drop_params = True
		provider_doc = frappe.get_doc("AI Provider", provider)
		api_key = _resolve_api_key(provider_doc)
		normalized_model = _normalize_model_name(model, provider, brand=provider_doc.get("provider_brand"))
		provider_name = normalized_model.split("/")[0]

		completion_kwargs: dict[str, Any] = {
			"model": normalized_model,
			"messages": messages,
			"temperature": 0.0 if temperature is None else temperature,
			"timeout": _provider_timeout(provider_doc),
		}
		if max_tokens:
			completion_kwargs["max_tokens"] = max_tokens
		if response_format:
			completion_kwargs["response_format"] = response_format

		api_base = _resolve_api_base(provider_doc)
		if api_base:
			completion_kwargs["api_base"] = api_base

		_drop_sampling_params_if_rejected(completion_kwargs, normalized_model)
		env_var_set = _setup_api_key(provider_name, api_key, completion_kwargs)

		try:
			response = litellm.completion(**completion_kwargs)
		except BadRequestError as exc:
			msg = str(exc).lower()
			if "unsupported value" in msg and "temperature" in msg:
				completion_kwargs.pop("temperature", None)
				response = litellm.completion(**completion_kwargs)
			elif "response_format" in completion_kwargs and _is_rf_rejection(exc):
				rf = completion_kwargs.pop("response_format", None)
				completion_kwargs["messages"] = _append_json_instruction(messages, rf)
				response = litellm.completion(**completion_kwargs)
			else:
				raise

		content = response.choices[0].message.content or ""
		usage = getattr(response, "usage", None)
		input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
		output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
		cost = 0.0
		try:
			raw_cost, _ = calculate_cost(
				model_name=model,
				input_tokens=input_tokens,
				output_tokens=output_tokens,
				litellm_response=response,
			)
			cost = round(float(raw_cost), 6)
		except (ValueError, TypeError, AttributeError, KeyError):
			pass

		budget = getattr(run_ctx, "budget", None)
		if budget is not None and cost > 0:
			budget.spend_so_far_usd = float(getattr(budget, "spend_so_far_usd", 0.0) or 0.0) + cost

		return {
			"ok": True,
			"response": content,
			"input_tokens": input_tokens,
			"output_tokens": output_tokens,
			"cost": cost,
		}
	except Exception as exc:  # boundary exception handler: external provider boundary
		from huf.ai.graph.error_copy import describe_exception

		return {
			"ok": False,
			"error": describe_exception(exc),
			"reason_code": "llm_error",
			"response": "",
			"input_tokens": 0,
			"output_tokens": 0,
			"cost": 0.0,
		}
	finally:
		_restore_env_var(env_var_set)
