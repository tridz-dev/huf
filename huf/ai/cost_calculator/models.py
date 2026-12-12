# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Cost result type, pricing snapshot and run-level accumulator."""

from dataclasses import dataclass, field
from datetime import datetime, timezone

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
    # Provenance and discount (filled by calculate_cost_detailed).
    list_cost: float | None = None  # cost before any negotiated discount (after batch factor)
    discount: dict | None = None  # {"applied": bool, ...}
    price_list: str | None = None
    price_list_synced_at: str | None = None
    resolution_path: str | None = None
    # Where the price source was chosen: model | provider | global | provider_reported.
    price_source_level: str | None = None
    price_source_setting: str | None = None  # e.g. "Automatic" (the choice, not the list used)
    price_source_provider: str | None = None
    price_source_resolved: str | None = None  # concrete list used, e.g. "genai-prices"


def _empty_rates():
    return {"input": None, "output": None, "cache_read": None, "cache_write": None}


def build_pricing_snapshot(
    result: CostResult,
    input_tokens: int = 0,
    cached_tokens: int = 0,
    cache_creation_tokens: int = 0,
    output_tokens: int = 0,
    rounds: list | None = None,
) -> dict:
    """JSON-able record of how a run was priced (stored on Agent Run)."""
    discount = result.discount if result.discount is not None else {"applied": False}
    list_cost = result.list_cost if result.list_cost is not None else result.cost
    return {
        "schema_version": 2,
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
        "price_list": result.price_list,
        "price_list_synced_at": result.price_list_synced_at,
        "resolution_path": result.resolution_path,
        "price_source_level": result.price_source_level,
        "price_source_setting": result.price_source_setting,
        "price_source_provider": result.price_source_provider,
        "price_source_resolved": result.price_source_resolved,
        "list_cost": list_cost,
        "discount": discount,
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
        list_cost = (
            round(sum((r.list_cost if r.list_cost is not None else r.cost) for r in priced), 10)
            if priced
            else None
        )
        applied = [r for r in priced if (r.discount or {}).get("applied")]
        if applied:
            first = applied[0].discount
            discount = {
                "applied": True,
                "type": first.get("type") if len({r.discount.get("type") for r in applied}) == 1 else "mixed",
                "rule_ref": first.get("rule_ref"),
                "level": first.get("level"),
                "list_cost": list_cost,
                "net_cost": cost,
            }
            for key in ("percent", "rates"):
                if key in first and len(applied) == 1:
                    discount[key] = first[key]
        else:
            discount = {"applied": False}
        summary = CostResult(
            cost=cost,
            source=source,
            status=status,
            rates=rates,
            pricing_version=ref.pricing_version,
            list_cost=list_cost,
            discount=discount,
            price_list=ref.price_list if source != "mixed" else None,
            price_list_synced_at=ref.price_list_synced_at if source != "mixed" else None,
            resolution_path=ref.resolution_path if source != "mixed" else "Mixed sources",
            price_source_level=ref.price_source_level if source != "mixed" else None,
            price_source_setting=ref.price_source_setting if source != "mixed" else None,
            price_source_provider=ref.price_source_provider if source != "mixed" else None,
            price_source_resolved=ref.price_source_resolved if source != "mixed" else None,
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
