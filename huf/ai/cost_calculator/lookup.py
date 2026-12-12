# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Per-model price lookups (custom prices, price source, genai-prices) and the pricing cache."""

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

	``price_source`` is the effective choice from the global -> provider -> model hierarchy:
	"Automatic", "LiteLLM", "genai-prices", "models.dev" or "Custom" (a model with the legacy
	``use_custom_pricing`` flag is always Custom). ``price_source_level`` says where it was set
	(model | provider | global); ``price_source_provider`` is the provider name.
	"""
	default = {
		"price_source": "Automatic",
		"provider": None,
		"brand": None,
		"price_source_level": "global",
		"price_source_provider": None,
	}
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
		from huf.ai.cost_calculator.price_source import resolve_price_source

		row = frappe.db.get_value(
			"AI Model", model_name, ["price_source", "use_custom_pricing", "provider"], as_dict=True
		)
		if row:
			info = resolve_price_source(model_name, model_row=row)
			meta["provider"] = row.get("provider")
			meta["price_source"] = info["effective"]
			meta["price_source_level"] = info["level"]
			meta["price_source_provider"] = info["provider"]
			meta["model_setting"] = info["model_setting"]
			meta["provider_setting"] = info["provider_setting"]
			meta["global_setting"] = info["global_setting"]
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


def clear_price_caches() -> None:
	"""Delete every cached price lookup (model meta, custom pricing and provider discounts)."""
	try:
		cache = frappe.cache()
		cache.delete_keys("huf_model_price_meta:")
		cache.delete_keys("huf_model_pricing:")
		cache.delete_keys("huf_provider_discount:")
	except Exception as exc:  # best-effort pricing cache operation
		frappe.logger("huf").debug(f"Price cache clear failed: {exc!s}")
	try:
		# Per-request cached single value (the global default price source).
		frappe.db.value_cache.pop("Agent Settings", None)
	except Exception:
		pass


def invalidate_price_caches_after_commit() -> None:
	"""Clear price caches once the current transaction commits.

	Clearing before the commit would let a concurrent run repopulate the cache from the
	old committed values. Outside a transaction hook (no ``after_commit``) it clears now.
	"""
	try:
		frappe.db.after_commit.add(clear_price_caches)
	except Exception:
		clear_price_caches()
