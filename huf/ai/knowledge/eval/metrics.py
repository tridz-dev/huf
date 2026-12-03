"""Pure retrieval metrics (no frappe, no I/O).

A ranked result list is represented as ``hits``: for each returned result, the set of
expectation indexes it satisfies (empty set = irrelevant). ``total_expected`` is the
number of expectations of the case.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def _top(hits: Sequence[frozenset | set], k: int):
	return list(hits)[: max(0, k)]


def precision_at_k(hits, k: int) -> float:
	if k <= 0:
		return 0.0
	return sum(1 for h in _top(hits, k) if h) / k


def recall_at_k(hits, total_expected: int, k: int) -> float:
	if total_expected <= 0:
		return 0.0
	covered = set().union(*_top(hits, k)) if _top(hits, k) else set()
	return len(covered) / total_expected


def hit_rate_at_k(hits, k: int) -> float:
	return 1.0 if any(_top(hits, k)) else 0.0


def reciprocal_rank(hits) -> float:
	for i, h in enumerate(hits, start=1):
		if h:
			return 1.0 / i
	return 0.0


def ndcg_at_k(hits, total_expected: int, k: int) -> float:
	"""Binary-relevance nDCG; ideal ranking holds ``min(total_expected, k)`` relevant results."""
	dcg = sum(1.0 / math.log2(i + 1) for i, h in enumerate(_top(hits, k), start=1) if h)
	ideal_n = min(max(total_expected, 0), k)
	idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_n + 1))
	return dcg / idcg if idcg else 0.0


def abstain_correct(result_count: int) -> float:
	"""1.0 when a no-answer (or denied) case returned nothing."""
	return 1.0 if result_count == 0 else 0.0


def percentile(values: Sequence[float], pct: float) -> float:
	"""Nearest-rank percentile (deterministic, no interpolation)."""
	if not values:
		return 0.0
	ordered = sorted(values)
	rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
	return ordered[min(rank, len(ordered)) - 1]


def mean(values: Sequence[float]) -> float:
	return sum(values) / len(values) if values else 0.0


def case_metrics(hits, total_expected: int, k: int) -> dict[str, float]:
	return {
		f"precision@{k}": precision_at_k(hits, k),
		f"recall@{k}": recall_at_k(hits, total_expected, k),
		f"hit_rate@{k}": hit_rate_at_k(hits, k),
		"mrr": reciprocal_rank(hits),
		f"ndcg@{k}": ndcg_at_k(hits, total_expected, k),
	}
