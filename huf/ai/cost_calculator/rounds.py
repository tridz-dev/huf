# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Helpers the LiteLLM provider uses to price rounds and shape cost fields on its results."""

from huf.ai.cost_calculator.models import CostAccumulator, CostResult


def price_round(model, pricing_model, round_usage, litellm_response=None, provider_cost=None):
    """Price one round without ever raising; failures become a ``failed`` CostResult."""
    from huf.ai import cost_calculator as cc

    try:
        return cc.calculate_cost_detailed(
            model_name=model,
            input_tokens=round_usage["input_tokens"],
            output_tokens=round_usage["output_tokens"],
            cached_tokens=round_usage["cache_read_tokens"],
            cache_creation_tokens=round_usage["cache_write_tokens"],
            litellm_response=litellm_response,
            provider_cost=provider_cost,
            litellm_model=pricing_model,
        )
    except Exception as e:  # cost is best-effort and must never break a run
        return CostResult(cost=None, source="unknown", status="failed", error=str(e)[:500])


def cost_fields(finalized: dict) -> dict:
    """``CostAccumulator.finalize()`` output as the ``cost*`` keyword/dict fields providers return."""
    return {
        "cost": finalized["cost"],
        "cost_source": finalized["source"],
        "cost_status": finalized["status"],
        "cost_snapshot": finalized["snapshot"],
    }


def price_simple_completion(model, pricing_model, response, input_tokens: int, output_tokens: int) -> dict:
    """Cost fields for a single non-agentic completion (cost rounded to 6 places, or None)."""
    usage = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }
    acc = CostAccumulator()
    acc.add(price_round(model, pricing_model, usage, litellm_response=response), input_tokens, output_tokens)
    fields = cost_fields(acc.finalize())
    fields["cost"] = round(float(fields["cost"]), 6) if fields["cost"] is not None else None
    return fields
