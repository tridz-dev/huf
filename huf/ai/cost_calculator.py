# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""
HUF Cost Calculator
===================
Single source of truth for all LLM cost calculations.

Priority order (see calculate_cost_detailed):
  1. Provider-reported cost (explicit, or usage.cost on the response, e.g. OpenRouter)
  2. Custom prices defined on the AI Model DocType
  3. LiteLLM price table (completion_cost, or cost_per_token when there is no response);
     a 0 cost is valid when the model is known to LiteLLM
  4. 0.0 with source="local_no_pricing" for local/self-hosted providers (e.g. Ollama)
  5. cost None, source="unknown", status="unavailable" (unpriced, NOT free)

Custom cache rates: a blank/0 cached-read or cache-write rate on the AI Model bills
those tokens at the input rate (Frappe stores an empty Float as 0, so 0 cannot mean free).

Formula (industry standard — same as Langfuse, Portkey, Anthropic):
  cost = (input_tokens  / 1_000_000) * input_cost_per_1m_tokens
       + (output_tokens / 1_000_000) * output_cost_per_1m_tokens
       + (cached_tokens / 1_000_000) * cached_input_cost_per_1m_tokens              # optional
       + (cache_creation_tokens / 1_000_000) * cached_input_write_cost_per_1m_tokens  # optional

cached_tokens and cache_creation_tokens are both subsets of input_tokens (not
additional tokens on top of it), so they are subtracted from input_tokens
before the regular input rate is applied.

Usage:
  from huf.ai.cost_calculator import calculate_cost

  cost_usd, source = calculate_cost(
      model_name="gpt-4o",
      input_tokens=1000,
      output_tokens=500,
      cached_tokens=200,
      litellm_response=response,   # pass the raw litellm response for auto-fallback
  )
  # source is one of: "provider_reported" | "custom" | "genai_prices" | "litellm"
  #                    | "local_no_pricing" | "unknown"
  # (calculate_cost keeps the legacy (float, str) shape; use calculate_cost_detailed
  # to tell unpriced apart from free.)
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone

import frappe

# Redis TTL for cached pricing data (seconds)
_PRICING_CACHE_TTL = 600  # 10 minutes


def get_model_pricing(model_name: str) -> dict | None:
    """
    Return custom pricing from AI Model DocType, or None if not configured.

    Result is cached in Redis (10-minute TTL) to avoid a DB hit on every
    request. Cache is explicitly invalidated by AIModel.on_update().

    Returns a dict with keys:
        input_cost_per_1m_tokens       (float)
        output_cost_per_1m_tokens      (float)
        cached_input_cost_per_1m_tokens (float | None)
        cached_input_write_cost_per_1m_tokens (float | None)
    or None if no custom pricing is configured for the model.
    """
    if not model_name:
        return None

    cache_key = f"huf_model_pricing:{model_name}"

    try:
        cached = frappe.cache().get_value(cache_key)
        if cached is not None:
            # Sentinel: empty dict means "we checked, no custom pricing"
            return cached if cached else None
    except Exception as exc:  # best-effort pricing cache operation
        frappe.logger("huf").debug(f"Model pricing cache operation failed: {exc!s}")

    try:
        model_doc = frappe.db.get_value(
            "AI Model",
            model_name,
            [
                "use_custom_pricing",
                "input_cost_per_1m_tokens",
                "output_cost_per_1m_tokens",
                "cached_input_cost_per_1m_tokens",
                "cached_input_write_cost_per_1m_tokens",
            ],
            as_dict=True,
        )
    except Exception:
        return None

    if not model_doc:
        return None

    # Gate: user must explicitly enable custom pricing
    if not model_doc.get("use_custom_pricing"):
        # Cache sentinel (empty dict) so we don't re-query on every request
        try:
            frappe.cache().set_value(cache_key, {}, expires_in_sec=_PRICING_CACHE_TTL)
        except Exception:
            pass
        return None

    input_price = model_doc.get("input_cost_per_1m_tokens")
    output_price = model_doc.get("output_cost_per_1m_tokens")

    # Both prices must be present (0 is valid — free model)
    if input_price is None or output_price is None:
        try:
            frappe.cache().set_value(cache_key, {}, expires_in_sec=_PRICING_CACHE_TTL)
        except Exception:
            pass
        return None

    pricing = {
        "input_cost_per_1m_tokens": float(input_price),
        "output_cost_per_1m_tokens": float(output_price),
        # Cache-READ rate. Frappe Float fields store an empty value as 0, so
        # 0 cannot mean "free" (it would silently bill cache hits at $0 for
        # anyone who only filled input/output). 0/blank => bill at input rate.
        "cached_input_cost_per_1m_tokens": (
            float(model_doc["cached_input_cost_per_1m_tokens"])
            if model_doc.get("cached_input_cost_per_1m_tokens")
            else None
        ),
        # Cache-CREATION (write) rate. Treated as "configured" only when
        # non-zero — this Float field has no separate presence flag, so a
        # bare 0 means "not set" rather than "free cache writes".
        "cached_input_write_cost_per_1m_tokens": (
            float(model_doc["cached_input_write_cost_per_1m_tokens"])
            if model_doc.get("cached_input_write_cost_per_1m_tokens")
            else None
        ),
    }

    try:
        frappe.cache().set_value(cache_key, pricing, expires_in_sec=_PRICING_CACHE_TTL)
    except Exception as exc:  # best-effort pricing cache operation
        frappe.logger("huf").debug(f"Model pricing cache operation failed: {exc!s}")

    return pricing


def get_model_price_meta(model_name: str) -> dict:
    """Price source choice plus provider/brand for an AI Model (Redis-cached like get_model_pricing).

    ``price_source`` is "Automatic", "LiteLLM", "genai-prices", "models.dev" or "Custom"; a model
    with the legacy ``use_custom_pricing`` flag is always Custom.
    """
    default = {"price_source": "Automatic", "provider": None, "brand": None}
    if not model_name:
        return default
    cache_key = f"huf_model_price_meta:{model_name}"
    try:
        cached = frappe.cache().get_value(cache_key)
        if cached:
            return cached
    except Exception as exc:  # best-effort pricing cache operation
        frappe.logger("huf").debug(f"Model price meta cache operation failed: {exc!s}")
    meta = dict(default)
    try:
        row = frappe.db.get_value(
            "AI Model", model_name, ["price_source", "use_custom_pricing", "provider"], as_dict=True
        )
        if row:
            meta["provider"] = row.get("provider")
            if row.get("use_custom_pricing"):
                meta["price_source"] = "Custom"
            else:
                meta["price_source"] = row.get("price_source") or "Automatic"
            if meta["provider"]:
                meta["brand"] = frappe.db.get_value("AI Provider", meta["provider"], "provider_brand")
    except Exception:
        return default
    try:
        frappe.cache().set_value(cache_key, meta, expires_in_sec=_PRICING_CACHE_TTL)
    except Exception:
        pass
    return meta


def get_price_source(model_name: str) -> str:
    return get_model_price_meta(model_name)["price_source"]


def price_list_order(price_source: str, genai_fresh: bool, modelsdev_fresh: bool = False) -> list[str]:
    """Price lists to try after custom pricing, in order, for a Price Source choice.

    Shared by the run (calculate_cost_detailed) and the panel (get_effective_pricing)
    so they always agree. "Custom" only reaches here when the model has no usable
    custom rates, and then behaves like Automatic.
    """
    if price_source == "genai-prices":
        return ["genai_prices"]
    if price_source == "LiteLLM":
        return ["litellm"]
    if price_source == "models.dev":
        return ["models_dev"]
    # Automatic: models.dev is the last resort when genai-prices and LiteLLM both miss.
    return (["genai_prices"] if genai_fresh else []) + ["litellm"] + (["models_dev"] if modelsdev_fresh else [])


def _genai_pricing(model_name: str, litellm_model, resp_model, model_meta: dict, input_tokens=None):
    """``(pricing dict, found)`` from the genai-prices list, or None when unknown.

    ``found`` is price_sync.get_genai_entry's result; its rates reflect a tier
    only when ``input_tokens`` is given and above a stored tier start.
    """
    from huf.ai import price_sync

    names = [n for n in (litellm_model, resp_model) if n]
    found = price_sync.get_genai_entry(
        model_name,
        model_meta.get("provider"),
        model_meta.get("brand"),
        extra_names=names,
        input_tokens=input_tokens,
    )
    if not found:
        return None
    rates = found["rates"]
    pricing = {
        "input_cost_per_1m_tokens": rates["input"],
        "output_cost_per_1m_tokens": rates["output"],
        "cached_input_cost_per_1m_tokens": rates["cache_read"],
        "cached_input_write_cost_per_1m_tokens": rates["cache_write"],
    }
    return pricing, found


def _calculate_from_custom_pricing(
    pricing: dict,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    cache_creation_tokens: int = 0,
) -> float:
    """
    Apply the standard token-cost formula using custom pricing.

    Industry standard formula:
      cost = (input  / 1M) * input_price
           + (output / 1M) * output_price
           + (cached / 1M) * cached_price          (if cached_price is set)
           + (cache_creation / 1M) * cache_write_price  (if a non-zero write rate is set)

    Both cached (read) tokens and cache-creation (write) tokens are a subset
    of input_tokens as reported by the provider/LiteLLM — not additional
    tokens on top of it. If no explicit rate is configured for either one we
    do NOT double-charge them and we do NOT drop them either: they simply
    stay inside input_tokens and get billed at the regular input rate.
    """
    input_price = pricing["input_cost_per_1m_tokens"]
    output_price = pricing["output_cost_per_1m_tokens"]
    cached_price = pricing.get("cached_input_cost_per_1m_tokens")
    cache_write_price = pricing.get("cached_input_write_cost_per_1m_tokens")

    cost = 0.0
    remaining_input = input_tokens

    if cached_price is not None and cached_tokens > 0:
        # Cached (read) tokens are a subset of input tokens.
        # Bill the cached portion at the cached rate, remove it from the pool
        # billed at the regular rate.
        remaining_input = max(0, remaining_input - cached_tokens)
        cost += (cached_tokens / 1_000_000) * cached_price

    # Falsy (0 or None) means "not configured", not "configured as free". The
    # AI Model field is a plain Float with no separate presence flag, so a bare
    # 0 cannot be distinguished from unset -- get_model_pricing() already
    # normalises it, and this check keeps the invariant even for a caller that
    # builds a pricing dict without going through it. Unconfigured cache-write
    # tokens stay in the base-rate pool rather than being billed as free.
    # (A 0 cache-READ rate passed in here is honoured as free; get_model_pricing
    # already maps a stored 0/blank AI Model value to None, i.e. input rate.)
    if cache_write_price and cache_creation_tokens > 0:
        # Cache-creation (write) tokens are likewise a subset of input tokens.
        # Same treatment: bill separately at the write rate, remove from the
        # pool billed at the regular rate.
        remaining_input = max(0, remaining_input - cache_creation_tokens)
        cost += (cache_creation_tokens / 1_000_000) * cache_write_price

    # Regular input rate for whatever is left (i.e. everything that wasn't
    # priced separately above — including cached/cache-creation tokens when
    # no explicit rate was configured for them).
    cost += (remaining_input / 1_000_000) * input_price

    # Always add output cost
    cost += (output_tokens / 1_000_000) * output_price

    return round(cost, 10)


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


@dataclass
class CostResult:
    """Outcome of pricing one LLM call.

    ``cost`` is None when no pricing source could price the call (status
    ``unavailable``) or every step errored (status ``failed``). A cost of 0.0
    with status ``calculated`` means genuinely free (custom 0, local model,
    or a zero-priced LiteLLM model).
    """

    cost: float | None
    source: str = "unknown"
    status: str = "calculated"
    error: str | None = None
    rates: dict = field(
        default_factory=lambda: {"input": None, "output": None, "cache_read": None, "cache_write": None}
    )
    pricing_version: str | None = None
    note: str | None = None


def _empty_rates():
    return {"input": None, "output": None, "cache_read": None, "cache_write": None}


def calculate_cost_detailed(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    cache_creation_tokens: int = 0,
    litellm_response=None,
    provider_cost: float | None = None,
    litellm_model: str | None = None,
) -> CostResult:
    """Price one call and report where the number came from.

    Priority: provider_reported > custom > price list > local_no_pricing > unknown.
    The price list follows the AI Model's Price Source: LiteLLM (LiteLLM only),
    genai-prices (genai-prices only) or Automatic (genai-prices when it knows the
    model and was synced in the last 14 days, otherwise LiteLLM).
    ``litellm_model`` is the LiteLLM-format name (e.g. ``openai/gpt-4o``) used
    for price-table lookups; it defaults to ``model_name``.
    """
    input_tokens = int(input_tokens or 0)
    output_tokens = int(output_tokens or 0)
    cached_tokens = int(cached_tokens or 0)
    cache_creation_tokens = int(cache_creation_tokens or 0)
    errors: list[str] = []
    clean_steps = 0

    # 1. Provider-reported cost
    try:
        reported = _num(provider_cost)
        if reported is None:
            reported = extract_provider_cost(litellm_response)
        if reported is not None:
            return CostResult(
                cost=float(reported),
                source="provider_reported",
                status="calculated",
                rates=_empty_rates(),
                pricing_version="provider_reported",
            )
        clean_steps += 1
    except Exception as e:
        errors.append(f"provider: {e!s}")
        _log_cost_error("Cost Calculator Provider", model_name, e)

    # 2. HUF custom pricing
    try:
        pricing = get_model_pricing(model_name)
        if pricing is not None:
            cost = _calculate_from_custom_pricing(
                pricing,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cached_tokens=cached_tokens,
                cache_creation_tokens=cache_creation_tokens,
            )
            return CostResult(
                cost=cost,
                source="custom",
                status="calculated",
                rates=get_custom_rates(pricing),
                pricing_version="custom",
            )
        clean_steps += 1
    except Exception as e:
        errors.append(f"custom: {e!s}")
        _log_cost_error("Cost Calculator Custom", model_name, e)

    model_meta = {"price_source": "Automatic", "provider": None, "brand": None}
    try:
        model_meta = get_model_price_meta(model_name)
    except Exception:
        pass
    price_source = model_meta.get("price_source") or "Automatic"
    sync_meta: dict = {}
    try:
        from huf.ai import price_sync

        sync_meta = price_sync.get_sync_meta()
    except Exception as e:
        errors.append(f"genai_prices: {e!s}")
    modelsdev_meta: dict = {}
    try:
        from huf.ai import price_sync

        modelsdev_meta = price_sync.get_modelsdev_meta()
    except Exception as e:
        errors.append(f"models_dev: {e!s}")
    order = price_list_order(
        price_source, bool(sync_meta.get("fresh")), bool(modelsdev_meta.get("fresh"))
    )
    lookup_model = litellm_model or model_name
    resp_model = _get(litellm_response, "model")

    # 3. genai-prices list (Automatic only while the synced copy is fresh)
    tier_fallback = False
    if "genai_prices" in order:
        try:
            explicit = price_source == "genai-prices"
            genai = _genai_pricing(
                model_name,
                litellm_model,
                resp_model,
                model_meta,
                # Tier rates are applied only when the model is pinned to genai-prices.
                input_tokens=input_tokens if explicit else None,
            )
            if genai is not None:
                genai_pricing, found = genai
                over_tier = found["tiered"] and (
                    found["threshold"] is None or input_tokens > found["threshold"]
                )
                if explicit or not over_tier:
                    note = None
                    if explicit and found["tiered"] and not found["tier_applied"] and found["threshold"] is None:
                        note = "tiered: base rate applied"
                    return CostResult(
                        cost=_calculate_from_custom_pricing(
                            genai_pricing,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            cached_tokens=cached_tokens,
                            cache_creation_tokens=cache_creation_tokens,
                        ),
                        source="genai_prices",
                        status="calculated",
                        rates=found["rates"],
                        pricing_version=price_sync.pricing_version(sync_meta),
                        note=note,
                    )
                # Automatic, tiered model above its first tier: the base rate would
                # under-bill, so fall through to LiteLLM (retried with tier rates below
                # if LiteLLM cannot price the model).
                tier_fallback = True
        except Exception as e:
            errors.append(f"genai_prices: {e!s}")
            _log_cost_error("Cost Calculator genai-prices", model_name, e)

    # 4. LiteLLM price table (skipped when the model is pinned to genai-prices)
    if "litellm" in order:
        try:
            names = [n for n in (lookup_model, resp_model, model_name) if n]
            entry = _litellm_entry(*names)
            litellm_cost = None
            if litellm_response is not None:
                try:
                    from litellm import completion_cost

                    litellm_cost = _num(completion_cost(completion_response=litellm_response))
                except Exception as e:
                    # Expected for models LiteLLM cannot price; fall through quietly.
                    frappe.logger("huf").debug(f"completion_cost failed for '{model_name}': {e!s}")
            if litellm_cost is None and entry is not None and lookup_model:
                from litellm import cost_per_token

                prompt_cost, completion_cost_ = cost_per_token(
                    model=lookup_model,
                    prompt_tokens=input_tokens,
                    completion_tokens=output_tokens,
                    cache_read_input_tokens=cached_tokens,
                    cache_creation_input_tokens=cache_creation_tokens,
                )
                litellm_cost = float(prompt_cost) + float(completion_cost_)
            if litellm_cost == 0 and _is_local_model(model_name, litellm_response):
                # A $0 LiteLLM entry for a self-hosted model (e.g. ollama/*) is
                # better described as local than as a LiteLLM price.
                litellm_cost = None
            if litellm_cost is not None and (litellm_cost > 0 or entry is not None):
                return CostResult(
                    cost=litellm_cost,
                    source="litellm",
                    status="calculated",
                    rates=get_litellm_rates(*names) or _empty_rates(),
                    pricing_version=_litellm_pricing_version(),
                )
            clean_steps += 1
        except Exception as e:
            errors.append(f"litellm: {e!s}")
            _log_cost_error("Cost Calculator Priority 2", model_name, e)

    # 4b. LiteLLM could not price an above-tier call: use genai-prices tier rates.
    if tier_fallback:
        try:
            genai = _genai_pricing(
                model_name, litellm_model, resp_model, model_meta, input_tokens=input_tokens
            )
            if genai is not None:
                genai_pricing, found = genai
                return CostResult(
                    cost=_calculate_from_custom_pricing(
                        genai_pricing,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        cached_tokens=cached_tokens,
                        cache_creation_tokens=cache_creation_tokens,
                    ),
                    source="genai_prices",
                    status="calculated",
                    rates=found["rates"],
                    pricing_version=price_sync.pricing_version(sync_meta),
                    note=(
                        "tiered: base rate applied"
                        if not found["tier_applied"] and found["threshold"] is None
                        else None
                    ),
                )
        except Exception as e:
            errors.append(f"genai_prices: {e!s}")
            _log_cost_error("Cost Calculator genai-prices tier retry", model_name, e)

    # 4c. models.dev catalogue (pinned, or last resort when genai-prices and LiteLLM both miss)
    if "models_dev" in order:
        try:
            from huf.ai import price_sync

            names = [n for n in (litellm_model, resp_model) if n]
            rates = price_sync.get_modelsdev_rates(
                model_name,
                model_meta.get("provider"),
                model_meta.get("brand"),
                extra_names=names,
                input_tokens=input_tokens,
            )
            if rates is not None:
                return CostResult(
                    cost=_calculate_from_custom_pricing(
                        {
                            "input_cost_per_1m_tokens": rates["input"],
                            "output_cost_per_1m_tokens": rates["output"],
                            "cached_input_cost_per_1m_tokens": rates["cache_read"],
                            "cached_input_write_cost_per_1m_tokens": rates["cache_write"],
                        },
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        cached_tokens=cached_tokens,
                        cache_creation_tokens=cache_creation_tokens,
                    ),
                    source="models_dev",
                    status="calculated",
                    rates=rates,
                    pricing_version=price_sync.modelsdev_pricing_version(modelsdev_meta),
                )
        except Exception as e:
            errors.append(f"models_dev: {e!s}")
            _log_cost_error("Cost Calculator models.dev", model_name, e)

    # 5. Local provider without pricing
    try:
        if _is_local_model(model_name, litellm_response):
            return CostResult(
                cost=0.0,
                source="local_no_pricing",
                status="calculated",
                rates={"input": 0.0, "output": 0.0, "cache_read": 0.0, "cache_write": 0.0},
                pricing_version=_litellm_pricing_version(),
            )
        clean_steps += 1
    except Exception as e:
        errors.append(f"local: {e!s}")
        _log_cost_error("Cost Calculator Local", model_name, e)

    # 6. Nothing could price it
    if errors and clean_steps == 0:
        return CostResult(
            cost=None,
            source="unknown",
            status="failed",
            error="; ".join(errors)[:500],
            rates=_empty_rates(),
            pricing_version=None,
        )
    return CostResult(
        cost=None,
        source="unknown",
        status="unavailable",
        error="; ".join(errors)[:500] if errors else None,
        rates=_empty_rates(),
        pricing_version=_litellm_pricing_version(),
    )


def _log_cost_error(title: str, model_name: str, exc: Exception):
    try:
        frappe.log_error(title=title, message=f"Cost step failed for '{model_name}': {exc!s}")
    except Exception:
        pass


def calculate_cost(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    litellm_response=None,
    *,
    cache_creation_tokens: int = 0,
    provider_cost: float | None = None,
    litellm_model: str | None = None,
) -> tuple[float, str]:
    """Backward-compatible wrapper: ``(cost_usd, source)``.

    An unpriced call returns ``(0.0, "unknown")``. New code should use
    :func:`calculate_cost_detailed` so unpriced is not confused with free.
    """
    result = calculate_cost_detailed(
        model_name,
        input_tokens,
        output_tokens,
        cached_tokens=cached_tokens,
        cache_creation_tokens=cache_creation_tokens,
        litellm_response=litellm_response,
        provider_cost=provider_cost,
        litellm_model=litellm_model,
    )
    return (result.cost if result.cost is not None else 0.0), result.source


def build_pricing_snapshot(
    result: CostResult,
    input_tokens: int = 0,
    cached_tokens: int = 0,
    cache_creation_tokens: int = 0,
    output_tokens: int = 0,
    rounds: list | None = None,
) -> dict:
    """JSON-able record of how a run was priced (stored on Agent Run)."""
    return {
        "schema_version": 1,
        "source": result.source,
        "status": result.status,
        "rates": dict(result.rates or _empty_rates()),
        "tokens": {
            "input": int(input_tokens or 0),
            "cached": int(cached_tokens or 0),
            "cache_creation": int(cache_creation_tokens or 0),
            "output": int(output_tokens or 0),
        },
        "pricing_version": result.pricing_version,
        "priced_at": datetime.now(timezone.utc).isoformat(),
        "rounds": rounds
        if rounds is not None
        else [{"source": result.source, "cost": result.cost}],
    }


class CostAccumulator:
    """Sums per-round CostResults into one run-level cost + pricing snapshot."""

    MAX_ROUNDS_IN_SNAPSHOT = 50

    def __init__(self):
        self.results: list[CostResult] = []
        self.input_tokens = 0
        self.cached_tokens = 0
        self.cache_creation_tokens = 0
        self.output_tokens = 0

    def add(self, result: CostResult, input_tokens=0, output_tokens=0, cached_tokens=0, cache_creation_tokens=0):
        self.results.append(result)
        self.input_tokens += int(input_tokens or 0)
        self.output_tokens += int(output_tokens or 0)
        self.cached_tokens += int(cached_tokens or 0)
        self.cache_creation_tokens += int(cache_creation_tokens or 0)

    def finalize(self) -> dict:
        """Return {cost, source, status, snapshot} for the accumulated rounds.

        cost is the sum of priced rounds (None when no round was priced).
        Any unpriced round makes status "unavailable" ("failed" if every
        round failed).
        """
        priced = [r for r in self.results if r.cost is not None]
        unpriced = [r for r in self.results if r.cost is None]
        cost = round(sum(r.cost for r in priced), 10) if priced else None
        sources = {r.source for r in priced}
        if not sources:
            source = "unknown"
        elif len(sources) == 1:
            source = next(iter(sources))
        else:
            source = "mixed"
        if not self.results:
            status = "unavailable"
        elif unpriced:
            status = "failed" if all(r.status == "failed" for r in unpriced) and not priced else "unavailable"
        else:
            status = "calculated"
        ref = priced[0] if priced else (self.results[0] if self.results else CostResult(None, status="unavailable"))
        rates = ref.rates if source != "mixed" else _empty_rates()
        summary = CostResult(
            cost=cost,
            source=source,
            status=status,
            rates=rates,
            pricing_version=ref.pricing_version,
        )
        rounds = [
            {"source": r.source, "cost": r.cost}
            for r in self.results[: self.MAX_ROUNDS_IN_SNAPSHOT]
        ]
        snapshot = build_pricing_snapshot(
            summary,
            input_tokens=self.input_tokens,
            cached_tokens=self.cached_tokens,
            cache_creation_tokens=self.cache_creation_tokens,
            output_tokens=self.output_tokens,
            rounds=rounds,
        )
        return {"cost": cost, "source": source, "status": status, "snapshot": snapshot}


def resolve_run_cost(
    payload,
    model_name: str,
    litellm_model: str | None,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    cache_creation_tokens: int = 0,
) -> dict:
    """Decide the final cost fields for an Agent Run.

    ``payload`` is the provider result (object) or stream ``complete`` chunk
    (dict). When it carries ``cost_status`` the provider already priced every
    round and its figures are trusted as-is; otherwise (older/other providers)
    the run is priced here from the aggregate token counts.

    Returns {cost, source, status, snapshot_json}; ``cost`` may be None.
    """
    import json

    status = _get(payload, "cost_status")
    if status is not None:
        snapshot = _get(payload, "cost_snapshot")
        raw_cost = _get(payload, "cost")
        return {
            "cost": _num(raw_cost),
            "source": _get(payload, "cost_source") or "unknown",
            "status": status,
            "snapshot_json": json.dumps(snapshot) if snapshot is not None else None,
        }

    legacy_cost = _num(_get(payload, "cost"))
    try:
        result = calculate_cost_detailed(
            model_name,
            input_tokens,
            output_tokens,
            cached_tokens=cached_tokens,
            cache_creation_tokens=cache_creation_tokens,
            # A provider that returns a positive cost without pricing metadata
            # (older / non-LiteLLM providers) is trusted, as before.
            provider_cost=legacy_cost if legacy_cost and legacy_cost > 0 else None,
            litellm_model=litellm_model,
        )
    except Exception as e:
        result = CostResult(None, status="failed", error=str(e)[:500], rates=_empty_rates())
    acc = CostAccumulator()
    acc.add(result, input_tokens, output_tokens, cached_tokens, cache_creation_tokens)
    out = acc.finalize()
    return {
        "cost": out["cost"],
        "source": out["source"],
        "status": out["status"],
        "snapshot_json": json.dumps(out["snapshot"]),
    }


def invalidate_model_pricing_cache(model_name: str):
    """
    Invalidate the Redis pricing cache for a specific model.
    Called from AIModel.on_update().
    """
    if not model_name:
        return
    try:
        frappe.cache().delete_key(f"huf_model_pricing:{model_name}")
        frappe.cache().delete_key(f"huf_model_price_meta:{model_name}")
    except Exception as exc:  # best-effort pricing cache operation
        frappe.logger("huf").debug(f"Model pricing cache operation failed: {exc!s}")
