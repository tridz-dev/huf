# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Provider-reported cost extraction, local-model detection and LiteLLM/custom rate helpers."""

import frappe

def _is_local_model(model_name: str, litellm_response=None) -> bool:
    """
    Return True when the model is served by a local/self-hosted provider.

    Detection order:
      1. Model prefix on the model name (or on the litellm response's model):
         ``ollama`` / ``ollama_chat``.
      2. Provider lookup: the linked AI Provider doc has ``is_local_llm`` set.
    """
    candidates = [model_name or ""]
    if litellm_response is not None:
        if isinstance(litellm_response, dict):
            resp_model = litellm_response.get("model")
        else:
            resp_model = getattr(litellm_response, "model", None)
        if resp_model:
            candidates.append(resp_model)

    for candidate in candidates:
        if "/" in candidate and candidate.split("/", 1)[0].lower() in ("ollama", "ollama_chat"):
            return True

    try:
        provider = frappe.db.get_value("AI Model", model_name, "provider")
        if provider and frappe.db.get_value("AI Provider", provider, "is_local_llm"):
            return True
    except Exception:
        pass

    return False


def _num(value):
    """Return ``value`` as float when it is a real number (not bool), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _get(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def extract_provider_cost(litellm_response) -> float | None:
    """Return a provider-reported cost found on a response, or None.

    Sources: ``usage.cost`` (OpenRouter and compatible gateways) and, for
    OpenRouter only, LiteLLM's ``_hidden_params['response_cost']``.
    """
    if litellm_response is None:
        return None
    usage = _get(litellm_response, "usage")
    cost = _num(_get(usage, "cost"))
    if cost is None and usage is not None and not isinstance(usage, dict):
        extra = getattr(usage, "model_extra", None)
        if isinstance(extra, dict):
            cost = _num(extra.get("cost"))
    if cost is not None:
        return cost
    hidden = _get(litellm_response, "_hidden_params")
    if isinstance(hidden, dict) and hidden.get("custom_llm_provider") == "openrouter":
        return _num(hidden.get("response_cost"))
    return None


def _litellm_version() -> str:
    try:
        import litellm

        version = getattr(litellm, "__version__", None)
        if version:
            return str(version)
    except Exception:
        pass
    try:
        from importlib.metadata import version as _pkg_version

        return _pkg_version("litellm")
    except Exception:
        return "unknown"


def _litellm_pricing_version() -> str:
    return f"litellm=={_litellm_version()}"


def _litellm_entry(*names):
    """Return LiteLLM's price-table entry for the first matching name, or None."""
    import litellm

    table = getattr(litellm, "model_cost", None) or {}
    for name in names:
        if name and name in table:
            return table[name]
    return None


def _per_1m(value):
    value = _num(value)
    return None if value is None else round(value * 1_000_000, 8)


def get_litellm_rates(*names) -> dict | None:
    """Effective LiteLLM rates in USD per 1M tokens, or None when the model is unknown.

    Cache rates default to the input rate when LiteLLM has no dedicated entry,
    which mirrors how LiteLLM bills them.
    """
    try:
        entry = _litellm_entry(*names)
    except Exception:
        return None
    if not entry:
        return None
    input_rate = _per_1m(entry.get("input_cost_per_token"))
    output_rate = _per_1m(entry.get("output_cost_per_token"))
    cache_read = _per_1m(entry.get("cache_read_input_token_cost"))
    cache_write = _per_1m(entry.get("cache_creation_input_token_cost"))
    return {
        "input": input_rate,
        "output": output_rate,
        "cache_read": cache_read if cache_read is not None else input_rate,
        "cache_write": cache_write if cache_write is not None else input_rate,
    }


def get_custom_rates(pricing: dict | None) -> dict | None:
    """Effective custom rates (USD per 1M) from a get_model_pricing() dict."""
    if not pricing:
        return None
    input_rate = pricing["input_cost_per_1m_tokens"]
    cached = pricing.get("cached_input_cost_per_1m_tokens")
    write = pricing.get("cached_input_write_cost_per_1m_tokens")
    return {
        "input": input_rate,
        "output": pricing["output_cost_per_1m_tokens"],
        # Blank (or 0) bills at the input rate.
        "cache_read": cached if cached is not None else input_rate,
        # Blank (or 0) bills at the input rate.
        "cache_write": write if write else input_rate,
    }
