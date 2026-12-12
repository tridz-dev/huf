# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Price provenance and negotiated-discount application for cost results."""

import threading
from datetime import datetime, timezone

from huf.ai.cost_calculator.models import CostResult


def _cc():
    """The package module: tests patch lookups there, so resolve them at call time."""
    from huf.ai import cost_calculator

    return cost_calculator


# Per-thread scratch: the price metadata the last list-price lookup already fetched, so
# provenance does not fetch it a second time.
_calc_ctx = threading.local()

_PRICE_LIST_LABELS = {
    "custom": "Custom",
    "genai_prices": "genai-prices",
    "litellm": "LiteLLM",
    "models_dev": "models.dev",
    "provider_reported": "Provider reported",
}
# Sources the batch factor never applies to.
_NO_BATCH_SOURCES = ("local_no_pricing", "unknown", "provider_reported")
# Sources a negotiated discount never applies to (unless the provider-reported flag is on).
# A custom price is the user's net/negotiated price, so provider discounts are not applied on top.
_NO_DISCOUNT_SOURCES = _NO_BATCH_SOURCES + ("custom",)


def describe_resolution_path(
    price_source: str, source: str, genai_fresh: bool = False, modelsdev_fresh: bool = False
) -> str:
    """Human-readable "how was this price chosen", shared by runs and the price panel."""
    if source == "provider_reported":
        return "Provider-reported cost"
    if source == "custom":
        return "Custom price" if price_source == "Custom" else f"{price_source} -> custom price set on model"
    if source in ("local_no_pricing", "unknown", "none"):
        return f"{price_source} -> " + ("local model, no price" if source == "local_no_pricing" else "no price found")
    label = _PRICE_LIST_LABELS.get(source, source)
    if price_source == "Automatic":
        if source == "genai_prices":
            return f"Automatic -> {label} (fresh)"
        notes = []
        if not genai_fresh:
            notes.append("genai-prices stale or missing")
        elif source != "genai_prices":
            notes.append("not in genai-prices")
        return f"Automatic -> {label}" + (f" ({'; '.join(notes)})" if notes else "")
    return f"Price Source {price_source} -> {label}"


def _price_list_synced_at(source: str, sync_meta: dict, modelsdev_meta: dict) -> str | None:
    if source == "genai_prices":
        return sync_meta.get("last_synced_at") or None
    if source == "models_dev":
        return modelsdev_meta.get("last_synced_at") or None
    return None


def _attach_provenance(result: CostResult, model_name: str) -> None:
    sync_meta: dict = {}
    modelsdev_meta: dict = {}
    price_source = "Automatic"
    model_meta: dict = {}
    try:
        ctx = getattr(_calc_ctx, "meta", None)
        model_meta = getattr(_calc_ctx, "model_meta", None) or {}
        if ctx:
            price_source, sync_meta, modelsdev_meta = ctx
        elif result.source not in ("provider_reported", "custom"):
            price_source = _cc().get_model_price_meta(model_name).get("price_source") or "Automatic"
            from huf.ai import price_sync

            sync_meta = price_sync.get_sync_meta() or {}
            modelsdev_meta = price_sync.get_modelsdev_meta() or {}
        else:
            price_source = _cc().get_model_price_meta(model_name).get("price_source") or "Automatic"
    except Exception:
        pass
    if not isinstance(price_source, str):
        price_source = "Automatic"
    if not isinstance(sync_meta, dict):
        sync_meta = {}
    if not isinstance(modelsdev_meta, dict):
        modelsdev_meta = {}
    result.price_list = _PRICE_LIST_LABELS.get(result.source)
    try:
        if not isinstance(model_meta, dict) or not model_meta:
            model_meta = _cc().get_model_price_meta(model_name)
        if not isinstance(model_meta, dict):
            model_meta = {}
    except Exception:
        model_meta = {}
    if result.source == "provider_reported":
        result.price_source_level = "provider_reported"
    else:
        level = model_meta.get("price_source_level")
        result.price_source_level = level if isinstance(level, str) else None
        result.price_source_setting = price_source
        provider = model_meta.get("price_source_provider")
        result.price_source_provider = provider if isinstance(provider, str) else None
        if result.source == "custom":
            result.price_source_resolved = "Custom"
        elif result.source in _PRICE_LIST_LABELS:
            result.price_source_resolved = _PRICE_LIST_LABELS[result.source]
    synced = _price_list_synced_at(result.source, sync_meta, modelsdev_meta)
    result.price_list_synced_at = str(synced) if synced else None
    result.resolution_path = describe_resolution_path(
        price_source, result.source, bool(sync_meta.get("fresh")), bool(modelsdev_meta.get("fresh"))
    )


def _apply_negotiated_rates(rule_rates: dict, list_rates: dict, **tokens):
    """Cost with negotiated rates; blank negotiated rates fall back to the list rate."""
    list_rates = list_rates or {}
    input_rate = rule_rates.get("input") if rule_rates.get("input") is not None else list_rates.get("input")
    output_rate = rule_rates.get("output") if rule_rates.get("output") is not None else list_rates.get("output")
    if input_rate is None or output_rate is None:
        return None, None
    read = rule_rates.get("cache_read")
    if read is None:
        read = list_rates.get("cache_read")
    write = rule_rates.get("cache_write")
    if write is None:
        write = list_rates.get("cache_write")
    effective = {
        "input": input_rate,
        "output": output_rate,
        "cache_read": read if read is not None else input_rate,
        "cache_write": write if write is not None else input_rate,
    }
    cost = _cc()._calculate_from_custom_pricing(
        {
            "input_cost_per_1m_tokens": effective["input"],
            "output_cost_per_1m_tokens": effective["output"],
            "cached_input_cost_per_1m_tokens": effective["cache_read"],
            "cached_input_write_cost_per_1m_tokens": effective["cache_write"],
        },
        **tokens,
    )
    return cost, effective


def _apply_discount(
    result: CostResult, model_name: str, batch_factor: float, priced_on=None, **tokens
) -> None:
    """Replace ``result.cost`` with the net cost and fill ``result.discount``."""
    result.discount = {"applied": False}
    if result.cost is None:
        return
    result.list_cost = result.cost
    if result.source == "unknown":
        return
    meta = _cc().get_model_price_meta(model_name)
    provider = meta.get("provider") if isinstance(meta, dict) else None
    if not isinstance(provider, str):
        return
    from huf.ai.cost_calculator import discounts

    rule = discounts.resolve_discount(
        provider, model_name, priced_on or datetime.now(timezone.utc).date()
    )
    if not isinstance(rule, dict):
        return
    if result.source in _NO_DISCOUNT_SOURCES and not (
        result.source == "provider_reported" and rule.get("apply_to_provider_reported")
    ):
        return
    list_cost = result.cost
    if rule["type"] == "percent":
        pct = float(rule.get("percent") or 0)
        if pct <= 0:
            return
        net = round(list_cost * (1 - pct / 100.0), 10)
        block = {"percent": pct}
    else:
        if result.source == "provider_reported":
            return  # rates cannot be re-applied to an amount the provider already priced
        net, effective = _apply_negotiated_rates(rule.get("rates") or {}, result.rates, **tokens)
        if net is None:
            return
        net = round(net * batch_factor, 10)
        block = {"rates": effective}
    result.cost = net
    result.discount = {
        "applied": True,
        "type": rule["type"],
        **block,
        "rule_ref": rule.get("rule_ref"),
        "level": rule.get("level"),
        "list_cost": list_cost,
        "net_cost": net,
    }
