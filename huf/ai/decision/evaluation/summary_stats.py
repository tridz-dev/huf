"""Small numeric helpers for the eval metrics: rates, MAE, calibration, latency and cost summaries."""

from __future__ import annotations

from typing import Iterable, Sequence

from huf.ai.decision.evaluation.common import _percentile


def _clamp01(value: float) -> float:
	return max(0.0, min(1.0, value))


def rate(numerator: float, denominator: float) -> float | None:
	"""``numerator / denominator`` or ``None`` when the denominator is zero."""
	if not denominator:
		return None
	return numerator / denominator


def mae(pairs: Sequence[tuple[float, float]]) -> float | None:
	"""Mean absolute error over ``(expected, actual)`` pairs."""
	if not pairs:
		return None
	return sum(abs(expected - actual) for expected, actual in pairs) / len(pairs)


def calibration(points: Sequence[tuple[float, bool]], bins: int = 10) -> dict:
	"""Reliability bins, expected calibration error and Brier score over ``(confidence, correct)``.

	``n_points`` is the number of points used (one per question answer with a confidence)."""
	clean = [(_clamp01(float(conf)), bool(ok)) for conf, ok in points if conf is not None]
	bins = max(1, int(bins))
	buckets: list[list[tuple[float, bool]]] = [[] for _ in range(bins)]
	for conf, ok in clean:
		buckets[min(bins - 1, int(conf * bins))].append((conf, ok))
	out_bins = []
	ece = 0.0
	for index, bucket in enumerate(buckets):
		item = {"lo": index / bins, "hi": (index + 1) / bins, "count": len(bucket), "mean_conf": None, "accuracy": None}
		if bucket:
			item["mean_conf"] = sum(c for c, _ in bucket) / len(bucket)
			item["accuracy"] = sum(1 for _, ok in bucket if ok) / len(bucket)
			ece += len(bucket) / len(clean) * abs(item["accuracy"] - item["mean_conf"])
		out_bins.append(item)
	if not clean:
		return {"bins": out_bins, "ece": None, "brier": None, "n_points": 0}
	brier = sum((conf - (1.0 if ok else 0.0)) ** 2 for conf, ok in clean) / len(clean)
	return {"bins": out_bins, "ece": ece, "brier": brier, "n_points": len(clean)}


def latency_percentiles(values: Iterable[float | None]) -> dict:
	"""p50, p95, p99 and mean over the non-null latencies."""
	ordered = sorted(float(v) for v in values if v is not None)
	if not ordered:
		return {"p50": None, "p95": None, "p99": None, "mean": None}
	return {
		"p50": _percentile(ordered, 0.50),
		"p95": _percentile(ordered, 0.95),
		"p99": _percentile(ordered, 0.99),
		"mean": sum(ordered) / len(ordered),
	}


def cost_summary(costs: Iterable[float | None], correct_count: int) -> dict:
	"""Total, mean and per-correct cost. ``cost_per_correct`` is ``None`` with no correct case."""
	known = [float(c) for c in costs if c is not None]
	total = sum(known)
	return {
		"total_cost": total,
		"mean_cost": rate(total, len(known)),
		"cost_per_correct": rate(total, correct_count),
	}
