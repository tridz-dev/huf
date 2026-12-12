"""Rerank pipeline: rerank merged candidates, cut to top-k, never break search.

Pure of Frappe: operates on result dicts (``text``, ``score``, ``norm_score``...) and a
``Reranker``; the retriever supplies the config and the reranker instance.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Any

from .base import SCORE_KIND, RerankConfig, Reranker, RerankResult

_log = logging.getLogger("huf.knowledge.rerank")

SKIP_DISABLED = "disabled"
SKIP_TIMEOUT = "timeout"
SKIP_ERROR = "error"
SKIP_NO_CANDIDATES = "no_candidates"
SKIP_EMPTY = "empty_result"


@dataclass
class RerankOutcome:
	items: list[dict[str, Any]]
	applied: bool = False
	skipped_reason: str | None = None
	latency_ms: float = 0.0
	cost_estimate: float | None = None
	dropped_below_min: int = 0
	info: dict[str, Any] = field(default_factory=dict)


def final_top_k(config: RerankConfig, requested_top_k: int) -> int:
	"""rerank_top_k caps the caller's top_k (never raises it)."""
	if config.top_k and config.top_k > 0:
		return min(config.top_k, requested_top_k)
	return requested_top_k


def _call_with_timeout(reranker: Reranker, query, texts, top_n, config: RerankConfig) -> RerankResult:
	timeout = (config.timeout_ms or 0) / 1000.0
	budget = config.budget()
	if not timeout:
		return reranker.rerank(query, texts, top_n, budget)
	pool = ThreadPoolExecutor(max_workers=1)
	future = pool.submit(reranker.rerank, query, texts, top_n, budget)
	try:
		return future.result(timeout=timeout)
	finally:
		pool.shutdown(wait=False, cancel_futures=True)


def apply_rerank(
	query: str,
	items: list[dict[str, Any]],
	config: RerankConfig,
	reranker: Reranker,
	top_k: int,
) -> RerankOutcome:
	"""Rerank ``items`` (already merged across sources, best first) and cut to the final top-k.

	On any failure (timeout, exception, budget cap, empty answer) the original order is
	returned, cut to ``top_k``, with ``skipped_reason`` set.
	"""
	k = final_top_k(config, top_k)
	original = items[:top_k]
	if not config.enabled:
		return RerankOutcome(items=original, skipped_reason=SKIP_DISABLED)
	if not items:
		return RerankOutcome(items=[], skipped_reason=SKIP_NO_CANDIDATES)

	pool_items = items[: max(config.candidates or 0, k)]
	texts = [(it.get("text") or "") for it in pool_items]
	try:
		result = _call_with_timeout(reranker, query, texts, len(texts), config)
	except FutureTimeout:
		_log.warning("rerank timed out after %sms; keeping original order", config.timeout_ms)
		return RerankOutcome(items=original, skipped_reason=SKIP_TIMEOUT)
	except Exception as exc:  # noqa: BLE001  (search must never fail because of rerank)
		_log.warning("rerank failed (%s); keeping original order", type(exc).__name__)
		return RerankOutcome(items=original, skipped_reason=SKIP_ERROR, info={"error": type(exc).__name__})

	if result.skipped_reason:
		return RerankOutcome(
			items=original,
			skipped_reason=result.skipped_reason,
			latency_ms=result.latency_ms,
			cost_estimate=result.cost_estimate,
		)

	seen: set[int] = set()
	ranked = []
	for s in sorted(result.scored, key=lambda s: s.score, reverse=True):
		if isinstance(s.index, int) and 0 <= s.index < len(pool_items) and s.index not in seen:
			seen.add(s.index)
			ranked.append(s)
	if not ranked:
		return RerankOutcome(
			items=original, skipped_reason=SKIP_EMPTY, latency_ms=result.latency_ms,
			cost_estimate=result.cost_estimate,
		)

	out, dropped = [], 0
	for s in ranked:
		if config.min_score and s.score < config.min_score:
			dropped += 1
			continue
		item = dict(pool_items[s.index])
		item["pre_rerank_score"] = item.get("score")
		item["pre_rerank_score_kind"] = item.get("score_kind")
		item["score"] = s.score
		item["score_kind"] = SCORE_KIND
		item["norm_score"] = max(0.0, min(1.0, s.score))
		out.append(item)
	return RerankOutcome(
		items=out[:k],
		applied=True,
		latency_ms=result.latency_ms,
		cost_estimate=result.cost_estimate,
		dropped_below_min=dropped,
	)
