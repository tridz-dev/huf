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

import frappe

from huf.ai.cost_calculator.discount_apply import (  # noqa: F401
    _NO_BATCH_SOURCES, _NO_DISCOUNT_SOURCES, _apply_discount, _attach_provenance, _calc_ctx, describe_resolution_path,
)
from huf.ai.cost_calculator.lookup import (  # noqa: F401
    _PRICING_CACHE_TTL,
    _calculate_from_custom_pricing,
    _genai_pricing,
    clear_price_caches,
    invalidate_price_caches_after_commit,
    get_model_price_meta,
    get_model_pricing,
    get_price_source,
    invalidate_model_pricing_cache,
    price_list_order,
)
from huf.ai.cost_calculator.models import (  # noqa: F401
    CostAccumulator,
    CostResult,
    _empty_rates,
    build_pricing_snapshot,
)
from huf.ai.cost_calculator.rates import (  # noqa: F401
    _get,
    _is_local_model,
    _litellm_entry,
    _litellm_pricing_version,
    _litellm_version,
    _num,
    _per_1m,
    extract_provider_cost,
    get_custom_rates,
    get_litellm_rates,
)


def _calculate_list_cost_detailed(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    cache_creation_tokens: int = 0,
    litellm_response=None,
    provider_cost: float | None = None,
    litellm_model: str | None = None,
) -> CostResult:
    """Price one call at list price and report where the number came from.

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
    _calc_ctx.meta = None
    _calc_ctx.model_meta = None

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
    _calc_ctx.meta = (price_source, sync_meta, modelsdev_meta)
    _calc_ctx.model_meta = model_meta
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


def calculate_cost_detailed(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    cache_creation_tokens: int = 0,
    litellm_response=None,
    provider_cost: float | None = None,
    litellm_model: str | None = None,
    batch_factor: float = 1.0,
    priced_on=None,
) -> CostResult:
    """Price one call: list price, then ``batch_factor``, then any negotiated discount.

    ``priced_on`` (date/datetime/ISO string) picks the discount rule window; default today (UTC).
    ``cost`` is net, ``list_cost`` before the discount; discounts skip local/unknown/custom
    prices and provider-reported costs (unless opted in).
    """
    result = _calculate_list_cost_detailed(
        model_name,
        input_tokens,
        output_tokens,
        cached_tokens=cached_tokens,
        cache_creation_tokens=cache_creation_tokens,
        litellm_response=litellm_response,
        provider_cost=provider_cost,
        litellm_model=litellm_model,
    )
    try:
        if batch_factor != 1.0 and result.cost is not None and result.source not in _NO_BATCH_SOURCES:
            result.cost = round(result.cost * batch_factor, 10)
        _attach_provenance(result, model_name)
        _apply_discount(
            result, model_name, batch_factor, priced_on=priced_on,
            input_tokens=int(input_tokens or 0), output_tokens=int(output_tokens or 0),
            cached_tokens=int(cached_tokens or 0), cache_creation_tokens=int(cache_creation_tokens or 0),
        )
    except Exception as e:  # a discount problem must never lose the list price
        _log_cost_error("Cost Calculator Discount", model_name, e)
        if result.discount is None:
            result.discount = {"applied": False}
        if result.list_cost is None:
            result.list_cost = result.cost
    return result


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
