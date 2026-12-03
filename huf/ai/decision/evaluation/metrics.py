"""get_policy_metrics: per-policy/version reliability and usage metrics."""

from __future__ import annotations

from collections import Counter
from typing import Any

import frappe


from huf.ai.decision.evaluation.common import (
	_BACKEND_ERROR_STATUSES,
	_TIMEOUT_STATUSES,
	_METRICS_FIELDS,
	_DEFAULT_ROW_LIMIT,
	_resolve_date_range,
	_parse_answers,
	_percentile,
)


def get_policy_metrics(
	policy: str,
	*,
	policy_version: str | None = None,
	surface: str | None = None,
	from_date: Any = None,
	to_date: Any = None,
	limit: int = _DEFAULT_ROW_LIMIT,
) -> dict:
	"""Per-policy/version metrics for the window, per IP §19.3.

	Args:
		policy: ``Decision Policy`` docname. Required -- this endpoint answers "how is this
			policy doing", not a site-wide rollup (``huf.ai.decision.analytics`` from T10.02
			already covers cross-policy spend aggregation).
		policy_version: Narrow to one ``Decision Policy Version``. When omitted, the window's
			calls are grouped by whichever version they actually ran under (``by_version``),
			plus an ``overall`` aggregate across all of them -- a policy that republished
			mid-window should not have its old and new version's numbers silently blended.
		surface: Narrow to one ``Decision Call.surface`` (a policy can be reused across more
			than one binding/surface).
		from_date / to_date: Window bounds (anything ``frappe.utils.get_datetime`` accepts).
			Defaults to the last 7 days, matching ``api.get_binding_stats``.
		limit: Row fetch cap (see ``_DEFAULT_ROW_LIMIT``); response reports ``sample_capped``.

	Returns:
		``{policy, policy_version, surface, from_date, to_date, sample_size, sample_capped,
		overall: <metrics>, by_version: {<version>: <metrics>, ...}}`` where ``<metrics>`` is
		the IP §19.3 list: ``decision_calls, success_rate, backend_error_rate, timeout_rate,
		average_latency_ms, p95_latency_ms, input_tokens, cost, low_confidence_rate,
		fallback_rate, no_match_rate, distribution_by_selected_option``. Rate fields are
		``None`` (not ``0.0``) when their denominator is zero, so a caller can distinguish
		"no calls" from "zero rate".
	"""
	from_dt, to_dt = _resolve_date_range(from_date, to_date)

	filters: dict[str, Any] = {"policy": policy, "started_at": ["between", [from_dt, to_dt]]}
	if policy_version:
		filters["policy_version"] = policy_version
	if surface:
		filters["surface"] = surface

	rows = frappe.get_list(
		"Decision Call",
		filters=filters,
		fields=list(_METRICS_FIELDS),
		order_by="started_at asc",
		limit_page_length=limit,
	)

	by_version: dict[str, list[dict]] = {}
	for row in rows:
		by_version.setdefault(row.get("policy_version") or "unversioned", []).append(row)

	return {
		"policy": policy,
		"policy_version": policy_version,
		"surface": surface,
		"from_date": str(from_dt),
		"to_date": str(to_dt),
		"sample_size": len(rows),
		"sample_capped": len(rows) >= limit,
		"overall": _aggregate_metric_rows(rows),
		"by_version": {version: _aggregate_metric_rows(group) for version, group in by_version.items()},
	}


def _aggregate_metric_rows(rows: list[dict]) -> dict:
	total = len(rows)
	if total == 0:
		return {
			"decision_calls": 0,
			"success_rate": None,
			"backend_error_rate": None,
			"timeout_rate": None,
			"average_latency_ms": None,
			"p95_latency_ms": None,
			"input_tokens": 0,
			"cost": 0.0,
			"low_confidence_rate": None,
			"fallback_rate": None,
			"no_match_rate": None,
			"distribution_by_selected_option": {},
		}

	status_counts = Counter(row.get("status") for row in rows)
	backend_errors = sum(status_counts.get(status, 0) for status in _BACKEND_ERROR_STATUSES)
	timeouts = sum(status_counts.get(status, 0) for status in _TIMEOUT_STATUSES)

	latencies = sorted(row["latency_ms"] for row in rows if isinstance(row.get("latency_ms"), (int, float)))
	input_tokens = sum(row.get("input_tokens") or 0 for row in rows)
	cost = sum(row.get("cost") or 0.0 for row in rows)
	fallback_count = sum(1 for row in rows if row.get("fallback_action"))

	gated_rows = [row for row in rows if row.get("gate_result")]
	low_confidence_count = sum(1 for row in gated_rows if row["gate_result"] == "uncertain")

	distribution: Counter[str] = Counter()
	no_match_count = 0
	for row in rows:
		row_has_no_match = False
		for answer in _parse_answers(row.get("answer_json")).values():
			value = answer.get("value")
			if not isinstance(value, str):
				continue
			if value == "none":
				row_has_no_match = True
			elif answer.get("kind") in ("select", "score"):
				distribution[value] += 1
		if row_has_no_match:
			no_match_count += 1

	return {
		"decision_calls": total,
		"success_rate": status_counts.get("success", 0) / total,
		"backend_error_rate": backend_errors / total,
		"timeout_rate": timeouts / total,
		"average_latency_ms": (sum(latencies) / len(latencies)) if latencies else None,
		"p95_latency_ms": _percentile(latencies, 0.95),
		"input_tokens": input_tokens,
		"cost": cost,
		"low_confidence_rate": (low_confidence_count / len(gated_rows)) if gated_rows else None,
		"fallback_rate": fallback_count / total,
		"no_match_rate": no_match_count / total,
		"distribution_by_selected_option": dict(distribution),
	}


# -- get_shadow_agreement / get_followed_advice ----------------------------------------------
