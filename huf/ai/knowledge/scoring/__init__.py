"""Score normalisation for knowledge retrieval.

Backends emit scores on incompatible scales (cosine similarity, ``1/(1+d)``
distance transforms, RRF fusion ranks, unbounded BM25). ``norm_score`` maps each
to 0..1 so thresholds and cross-source ordering never compare raw values of
different kinds.

Kinds:
  cosine    signed cosine similarity in [-1, 1] -> ``(s + 1) / 2``.
  distance  score is already a ``1 / (1 + d)`` transform of a distance (see
            ``distance_to_score``) -> clamped to 0..1.
  rrf       reciprocal rank fusion -> scaled by its theoretical maximum.
  bm25      unbounded, higher = better -> per-query min-max over the candidate
            set. APPROXIMATE and query-relative: never present it as a probability.
  rerank    hosted rerank score, already 0..1 -> clamped.
  unknown   not comparable: ``norm_score`` stays ``None``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from typing import Any

SCORE_KINDS = ("cosine", "distance", "bm25", "rrf", "rerank", "unknown")
THRESHOLD_MODES = ("raw", "normalized")
RRF_K = 60
# Reciprocal rank fusion of two lists, rank 1 in both.
RRF_MAX = 2.0 / (RRF_K + 1)
APPROX_KINDS = frozenset({"bm25"})


def _clamp01(value: float) -> float:
	return min(1.0, max(0.0, value))


def _finite(value: Any) -> float | None:
	try:
		number = float(value)
	except (TypeError, ValueError):
		return None
	return number if math.isfinite(number) else None


def distance_to_score(distance: float) -> float:
	"""``1 / (1 + d)`` for a non-negative distance."""
	return 1.0 / (1.0 + max(0.0, float(distance)))


def normalize_cosine(score: float) -> float:
	return _clamp01((score + 1.0) / 2.0)


def normalize_distance(score: float) -> float:
	return _clamp01(score)


def normalize_rrf(score: float) -> float:
	return _clamp01(score / RRF_MAX)


def normalize_bm25(scores: Sequence[float]) -> list[float]:
	"""Per-query min-max over the candidate set (query-relative, approximate)."""
	if not scores:
		return []
	lo, hi = min(scores), max(scores)
	if hi == lo:
		return [1.0 if hi > 0 else 0.0 for _ in scores]
	return [_clamp01((s - lo) / (hi - lo)) for s in scores]


def is_approximate(kind: str | None) -> bool:
	return kind in APPROX_KINDS


def normalize_scores(kind: str | None, scores: Sequence[float]) -> list[float | None]:
	"""Normalise raw scores of one kind (one candidate set) to 0..1 (``None`` = not comparable)."""
	cleaned = [_finite(s) for s in scores]
	if kind == "bm25":
		valid = [s for s in cleaned if s is not None]
		mapped = iter(normalize_bm25(valid))
		return [next(mapped) if s is not None else None for s in cleaned]
	fn = {
		"cosine": normalize_cosine,
		"distance": normalize_distance,
		"rrf": normalize_rrf,
		"rerank": normalize_distance,
	}.get(kind or "")
	if fn is None:
		return [None for _ in cleaned]
	return [fn(s) if s is not None else None for s in cleaned]


def apply_normalization(results: Iterable[Any], default_kind: str | None = None) -> list[Any]:
	"""Stamp ``score_kind`` / ``norm_score`` on ChunkResults of ONE source. Idempotent."""
	results = list(results)
	for r in results:
		if not getattr(r, "score_kind", None):
			r.score_kind = default_kind or "unknown"
	by_kind: dict[str, list[Any]] = {}
	for r in results:
		by_kind.setdefault(r.score_kind, []).append(r)
	for kind, group in by_kind.items():
		for r, norm in zip(group, normalize_scores(kind, [r.score for r in group]), strict=True):
			r.norm_score = norm
	return results


def resolve_threshold_mode(mode: str | None) -> str:
	"""Blank or unknown means ``raw`` (the legacy behaviour)."""
	return mode if mode in THRESHOLD_MODES else "raw"


def passes_threshold(item: dict[str, Any], min_score: float | None, mode: str | None) -> bool:
	"""Whether a result dict clears ``min_score``. ``None``/``0`` disables the threshold.

	In ``normalized`` mode a result without a ``norm_score`` (unknown kind) cannot be
	compared and is kept rather than silently dropped.
	"""
	min_score = _finite(min_score)
	if not min_score:
		return True
	if resolve_threshold_mode(mode) == "normalized":
		norm = item.get("norm_score")
		return True if norm is None else norm >= min_score
	return (item.get("score") or 0.0) >= min_score


def order_results(per_source: dict[str, list[dict[str, Any]]], top_k: int) -> list[dict[str, Any]]:
	"""Merge per-source result lists into one ordered top_k.

	Raw scores are only compared when every result shares one comparable kind
	(legacy behaviour). Mixed kinds order by ``norm_score`` when all have it, else
	round-robin across sources (each source keeps its own order).
	"""
	flat = [r for rows in per_source.values() for r in rows]
	if not flat:
		return []
	kinds = {r.get("score_kind") or "unknown" for r in flat}
	if len(per_source) <= 1 or (len(kinds) == 1 and "unknown" not in kinds):
		return sorted(flat, key=lambda r: r["score"], reverse=True)[:top_k]
	if all(r.get("norm_score") is not None for r in flat):
		return sorted(flat, key=lambda r: r["norm_score"], reverse=True)[:top_k]
	queues = [sorted(rows, key=lambda r: r["score"], reverse=True) for rows in per_source.values() if rows]
	merged: list[dict[str, Any]] = []
	while queues and len(merged) < top_k:
		for q in list(queues):
			merged.append(q.pop(0))
			if not q:
				queues.remove(q)
			if len(merged) >= top_k:
				break
	return merged
