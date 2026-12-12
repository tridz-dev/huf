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
