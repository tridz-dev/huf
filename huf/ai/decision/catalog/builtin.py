"""Built-in catalog entries. Pure data: the only place vendor names live.

``verification`` follows ``litellm-verification.md``: ``verified`` means the model appears in
LiteLLM's decisions provider table; ``documented`` means Huf has run it; ``unverified`` marks
generic templates. Base URLs that are not verified are left ``None`` for the user to supply,
and no prices are guessed.
"""

from __future__ import annotations

from typing import Any

_ADAPTER = "jev_system_one"
_S1 = "systemone"
_OD = "openai_decisions"

_CAPS_S1 = {
	"supports_select": True, "supports_judge": True, "supports_score": True,
	"supports_parallel_questions": True, "supports_probabilities": True, "supports_confidence": True,
}
#: OpenAI's decisions page documents probability, probabilities and confidence on answers
#: (checked 2026-12-05), so these entries keep the full flags. Templates stay conservative.
_CAPS_OD = {**_CAPS_S1}
_CAPS_OD_TEMPLATE = {**_CAPS_S1, "supports_probabilities": False, "supports_confidence": False}

_LITELLM_DOCS = "https://docs.litellm.ai/docs/decisions"


def _caps_for(key, wire):
	if wire in (_OD, "litellm_proxy_decisions"):
		return _CAPS_OD if key in ("openai/gpt-6-luna", "litellm/proxy-decisions") else _CAPS_OD_TEMPLATE
	return _CAPS_S1


def _e(key, label, vendor, family, wire, model_id, *, base=None, path=None, needs=("api_key", "base_url"),
	verification="verified", litellm_model=None, docs=_LITELLM_DOCS, notes=None) -> dict[str, Any]:
	return {
		"key": key, "label": label, "vendor": vendor, "family": family, "adapter_id": _ADAPTER,
		"wire_protocol": wire, "default_base_url": base,
		"endpoint_path": path if path is not None else ("/v1/decisions" if wire in (_OD, "litellm_proxy_decisions") else "/v1/systemone"),
		"provider_model_id": model_id,
		"capabilities": dict(_caps_for(key, wire)),
		"pricing": None, "docs_url": docs, "needs": list(needs),
		"verification": verification, "litellm_model": litellm_model, "notes": notes,
	}


BUILTIN_ENTRIES: list[dict[str, Any]] = [
	_e("typesafe/jev-latest", "TypeSafe Jev (latest)", "TypeSafe", "Jev", _S1, "jev-latest", litellm_model="typesafe/jev-latest"),
	_e("opencode-zen/jev-1.13", "Jev 1.13 (OpenCode Zen)", "OpenCode Zen", "Jev", _S1, "jev-1.13",
		base="https://opencode.ai/zen", needs=("api_key",), verification="documented", docs=None,
		notes="Live-checked 2026-12-09 on jev-1.13-free: POST /v1/systemone (also served under https://opencode.ai/inference/v1) takes the System One body and returns answers with probabilities and confidence on choice questions, noul on judge questions, and usage.input_tokens/output_tokens plus usage.cost (0 on the free tier). Box questions were not exercised."),
	_e("perplexity/pplx-decider-v1-27b", "Perplexity Decider v1 27B", "Perplexity", "Pplx Decider", _S1,
		"pplx-decider-v1-27b", litellm_model="perplexity/pplx-decider-v1-27b",
		notes="Perplexity's own API takes the System One body at POST /v1/decisions (docs.perplexity.ai); behind LiteLLM the path is /v1/systemone. No box questions."),
	_e("openai/gpt-6-luna", "OpenAI GPT-6 Luna Decisions", "OpenAI", "GPT-6 Luna", _OD, "gpt-6-luna",
		base="https://api.openai.com", needs=("api_key",), litellm_model="openai/gpt-6-luna"),
	_e("cloudflare/clef", "Cloudflare Clef", "Cloudflare", "Clef", _S1, "clef", litellm_model="cloudflare/clef",
		notes="Direct REST path is /client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clef; /v1/systemone applies behind LiteLLM. Box questions are not documented."),
	_e("cloudflare/clef-flash", "Cloudflare Clef Flash", "Cloudflare", "Clef", _S1, "clef-flash", litellm_model="cloudflare/clef-flash",
		notes="Direct REST path is /client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clef-flash. Box questions are not documented."),
	_e("cloudflare/clef-omni", "Cloudflare Clef Omni", "Cloudflare", "Clef", _S1, "clef-omni", litellm_model="cloudflare/clef-omni"),
	_e("gemini/gemini-decision-1", "Gemini Decision 1", "Google", "Gemini Decision", _S1, "gemini-decision-1",
		litellm_model="gemini/gemini-decision-1"),
	_e("azure_ai/microsoft-decision-1", "Microsoft Foundry Decision 1", "Microsoft", "Microsoft Decision", _S1, "",
		needs=("api_key", "base_url", "model_id"), litellm_model="azure_ai/<deployment>",
		notes="Enter your Foundry deployment name as the model id."),
	_e("openrouter/typesafe-jev-1.14", "Jev 1.14 via OpenRouter", "OpenRouter", "Jev", _S1, "typesafe/jev-1.14",
		base="https://openrouter.ai", path="/api/v1/systemone", needs=("api_key",),
		litellm_model="openrouter/typesafe/jev-1.14", notes="The provider is verified; the endpoint path comes from the earlier OpenRouter entry."),
	_e("laya/english", "Laya English (self-hosted)", "Laya", "Laya", _S1, "english", needs=("base_url",), litellm_model="laya/english",
		notes="Self-hosted: supply your own base URL. Laya serves System One at /v1/systemone (Bearer key only when LAYA_API_KEY is set); box is not documented."),
	_e("laya/multilingual", "Laya Multilingual (self-hosted)", "Laya", "Laya", _S1, "multilingual", needs=("base_url",), litellm_model="laya/multilingual",
		notes="Self-hosted: supply your own base URL. Laya serves System One at /v1/systemone (Bearer key only when LAYA_API_KEY is set); box is not documented."),
	_e("laya/typed-decisions", "Laya Typed Decisions (self-hosted)", "Laya", "Laya", _S1, "typed-decisions", needs=("base_url",),
		litellm_model="laya/typed-decisions", notes="Self-hosted: supply your own base URL. Laya serves System One at /v1/systemone (Bearer key only when LAYA_API_KEY is set); box is not documented."),
	_e("vllm/hosted", "vLLM (self-hosted)", "vLLM", "vLLM", _OD, "", needs=("base_url", "model_id"), litellm_model="hosted_vllm/<model>",
		notes="The vLLM provider is listed by LiteLLM; the endpoint path is unverified."),
	_e("litellm/proxy", "LiteLLM proxy (System One wire)", "LiteLLM", "LiteLLM proxy", "litellm_proxy_systemone", "",
		needs=("base_url", "model_id"), notes="Your own LiteLLM proxy (1.104.3 or newer) that forwards System One requests to the model you name."),
	_e("litellm/proxy-decisions", "LiteLLM proxy (OpenAI Decisions)", "LiteLLM", "LiteLLM proxy", "litellm_proxy_decisions", "",
		needs=("base_url", "model_id"), notes="Your own LiteLLM proxy that forwards OpenAI Decisions requests to the model you name."),
	_e("custom/system-one", "Custom endpoint (System One)", "Custom", "Custom", _S1, "", needs=("base_url", "model_id"),
		verification="unverified", docs=None),
	_e("custom/openai-decisions", "Custom endpoint (OpenAI Decisions)", "Custom", "Custom", _OD, "", needs=("base_url", "model_id"),
		verification="unverified", docs=None),
]


#: Auth mode per entry: ``needs_key`` (a key is required), ``optional`` (the endpoint may be
#: self-hosted: the user supplies a key or says none is needed) or ``none`` (no key is ever sent).
#: Entries not listed here are ``needs_key`` when ``needs`` has ``api_key`` and ``none`` otherwise.
AUTH_MODES: dict[str, str] = {
	"custom/system-one": "optional",
	"custom/openai-decisions": "optional",
	"vllm/hosted": "optional",
	"litellm/proxy": "optional",
	"litellm/proxy-decisions": "optional",
	"laya/english": "none",
	"laya/multilingual": "none",
	"laya/typed-decisions": "none",
}


def hook_entries() -> list[dict[str, Any]]:
	"""Example ``huf_decision_catalog`` provider. Built-ins load directly, so this returns nothing."""
	return []
