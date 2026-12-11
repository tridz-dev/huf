"""get_policy_metrics: per-policy/version reliability and usage metrics."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Sequence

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
from huf.ai.decision.evaluation.confusion import (  # noqa: F401  (re-exported)
	ABSTAIN_LABEL,
	NONE_LABEL,
	confusion_matrix,
	macro_f1,
	precision_recall_f1,
)
from huf.ai.decision.evaluation.counts import case_state, question_state  # noqa: F401
from huf.ai.decision.evaluation.summary_stats import (
	_clamp01,
	calibration,
	cost_summary,
	latency_percentiles,
	mae,
	rate,
)


def get_policy_metrics(
	policy: str,
	*,
	policy_version: str | None = None,
	surface: str | None = None,
	from_date: Any = None,
	to_date: Any = None,
	owner_user: str | None = None,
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
		owner_user: Restrict to calls made by this user (REST callers without admin).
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
	if owner_user:
		filters["owner_user"] = owner_user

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


# ---------------------------------------------------------------------------------------------
# Evaluation metrics over labelled eval sets (contract 2.7).
#
# Everything below is a pure function: no database, no frappe state. A "result" is a plain dict
# produced by the eval runner:
#
#   {"case_idx": int, "deployment": str, "weight": float, "outcome": "answered|abstained|error",
#    "per_question": {qid: {"kind", "expected", "actual", "confidence", "correct", "abs_err"}},
#    "correct": bool, "latency_ms": float | None, "cost": float | None}
#
# METRIC DEFINITIONS: see huf.ai.decision.evaluation.definitions (counts, denominators, confusion
# matrices, calibration). Every percentage in the report is shown next to the counts it came from.
# ---------------------------------------------------------------------------------------------

# Bumped whenever the way counts are defined changes. Runs stored with an older (or no) version
# keep their aggregates until someone recomputes them from the stored per-call results.
METRICS_VERSION = 2

# A judge answer is a probability that the answer is "yes". It is a decision only when it falls
# outside the undecided band around 0.5: p > 0.5 + band is yes, p < 0.5 - band is no, and
# anything inside (the policy question definition carries no threshold of its own, so the band
# is exactly p == 0.5, the same rule the shared answer presenter uses) is an abstention.
JUDGE_MIDPOINT = 0.5
UNDECIDED_BAND = 1e-9
SCORE_TOLERANCE = 0.1
_TRUE_WORDS = frozenset({"true", "yes", "y", "1", "pass", "positive"})
_FALSE_WORDS = frozenset({"false", "no", "n", "0", "fail", "negative"})


def coerce_bool(value: Any) -> bool | None:
	"""Read a judge label (bool, 0/1, yes/no/true/false) as a bool; ``None`` when unreadable."""
	if isinstance(value, bool):
		return value
	if isinstance(value, (int, float)):
		return bool(value)
	if isinstance(value, str):
		word = value.strip().lower()
		if word in _TRUE_WORDS:
			return True
		if word in _FALSE_WORDS:
			return False
	return None


def _as_float(value: Any) -> float | None:
	if isinstance(value, bool):
		return None
	if isinstance(value, (int, float)):
		return float(value)
	if isinstance(value, str):
		try:
			return float(value.strip())
		except ValueError:
			return None
	return None


def is_undecided_probability(probability: float | None) -> bool:
	"""True when a judge probability sits inside the undecided band around 0.5."""
	return probability is not None and abs(probability - JUDGE_MIDPOINT) <= UNDECIDED_BAND


def _label(kind: str, value: Any, abstained: bool = False) -> str:
	"""Confusion-matrix label for an expected or actual value."""
	if abstained:
		return ABSTAIN_LABEL
	if value is None:
		return NONE_LABEL
	if kind == "judge":
		flag = coerce_bool(value)
		return NONE_LABEL if flag is None else ("true" if flag else "false")
	return str(value)


def score_question(kind: str, expected: Any, actual: dict | None) -> dict:
	"""Score one question. ``actual`` is ``{"value", "probabilities", "confidence"}`` or ``None``
	(abstained / errored). Returns ``{kind, expected, actual, confidence, correct, abs_err,
	abstained}``. ``abstained`` is True when the call answered but the answer is undecided (answer
	kind ``undecided``, or a judge probability inside the undecided band): such an answer is never
	correct, has no ``actual`` label and carries no confidence, so it stays out of calibration."""
	out = {
		"kind": kind, "expected": expected, "actual": None, "confidence": None,
		"correct": False, "abs_err": None, "abstained": False,
	}
	if not actual:
		return out
	value = actual.get("value")
	probabilities = actual.get("probabilities") or {}
	confidence = _as_float(actual.get("confidence"))

	if actual.get("kind") == "undecided" or (isinstance(value, str) and value.strip().lower() in ("undecided", "abstain")):
		out["abstained"] = True
		return out
	if kind == "judge":
		probability = _as_float(value)
		if is_undecided_probability(probability):
			out["abstained"] = True
			return out
		predicted = None if probability is None else probability >= 0.5
		out["actual"] = predicted
		want = coerce_bool(expected)
		out["correct"] = predicted is not None and want is not None and predicted == want
		if confidence is None and probability is not None:
			confidence = max(probability, 1.0 - probability)
	elif kind == "score":
		number = _as_float(value)
		want_number = _as_float(expected)
		if want_number is not None and number is not None:
			out["actual"] = number
			out["abs_err"] = abs(number - want_number)
			out["correct"] = out["abs_err"] <= SCORE_TOLERANCE
		else:
			# Score questions rank candidates: compare the top-ranked candidate id.
			top = None
			if probabilities:
				top = max(probabilities, key=lambda key: probabilities[key])
			elif isinstance(value, str):
				top = value
			out["actual"] = top
			out["correct"] = top is not None and expected is not None and str(top) == str(expected)
			if confidence is None and top is not None and probabilities:
				confidence = _as_float(probabilities.get(top))
	else:
		out["actual"] = None if value is None else str(value)
		out["correct"] = value is not None and expected is not None and str(value) == str(expected)
		if confidence is None and probabilities and value in probabilities:
			confidence = _as_float(probabilities.get(value))

	out["confidence"] = None if confidence is None else _clamp01(confidence)
	return out


def score_case(expected: dict, actual: dict | None, questions: dict[str, str]) -> dict:
	"""Score one case. ``expected`` is ``{question_id: label}``; ``actual`` is
	``{question_id: {value, probabilities, confidence}}`` (``None`` when the call failed or
	abstained); ``questions`` maps question id to kind. Questions without an expected label are
	skipped. The case is correct when every scored question is; ``score`` is the mean per-question
	credit (score questions earn ``1 - min(abs_err, 1)``)."""
	per_question: dict[str, dict] = {}
	credits: list[float] = []
	for question_id, kind in questions.items():
		if not isinstance(expected, dict) or question_id not in expected:
			continue
		scored = score_question(kind, expected[question_id], (actual or {}).get(question_id))
		per_question[question_id] = scored
		if scored["abs_err"] is not None:
			credits.append(1.0 - min(scored["abs_err"], 1.0))
		else:
			credits.append(1.0 if scored["correct"] else 0.0)
	correct = bool(per_question) and all(item["correct"] for item in per_question.values())
	return {
		"per_question": per_question,
		"correct": correct,
		"score": (sum(credits) / len(credits)) if credits else 0.0,
	}


def accuracy(results: Sequence[dict]) -> float | None:
	"""Weighted share of correct results. Errors and abstentions count as wrong."""
	total = sum(_weight(item) for item in results)
	if not total:
		return None
	return sum(_weight(item) for item in results if item.get("correct")) / total


def _weight(item: dict) -> float:
	value = _as_float(item.get("weight"))
	return 1.0 if value is None or value < 0 else value


def _question_calibration(pairs: Sequence[tuple[dict, dict]]) -> dict:
	points = []
	cases = set()
	undecided = 0
	for item, row in pairs:
		state = question_state(item, row)
		if state == "undecided":
			undecided += 1
		elif state == "decided" and row.get("confidence") is not None:
			points.append((row["confidence"], row["correct"]))
			cases.add(item.get("case_idx"))
	return calibration(points) | {"n_cases": len(cases), "n_undecided_excluded": undecided}


def _per_question_metrics(kind: str, results: Sequence[dict], question_id: str) -> dict | None:
	pairs = [(item, item["per_question"][question_id]) for item in results if question_id in (item.get("per_question") or {})]
	if not pairs:
		return None
	rows = [row for _, row in pairs]
	states = [question_state(item, row) for item, row in pairs]
	n_correct = sum(1 for row in rows if row["correct"])
	n_decided = states.count("decided")
	n_undecided = states.count("undecided")
	n_errored = states.count("errored")
	out: dict[str, Any] = {
		"type": kind,
		"n": len(rows),
		# One vocabulary: every case is decided, undecided or errored for this question.
		"n_answered": n_decided,
		"n_decided": n_decided,
		"n_undecided": n_undecided,
		"n_errored": n_errored,
		"n_unanswered": n_undecided + n_errored,
		"n_correct": n_correct,
		"accuracy": rate(n_correct, len(rows)),
		"answered_accuracy": rate(n_correct, n_decided),
		"answered_rate": rate(n_decided, len(rows)),
		"undecided_rate": rate(n_undecided, len(rows)),
		"error_rate": rate(n_errored, len(rows)),
		"calibration": _question_calibration(pairs),
	}

	def actual_label(item: dict, row: dict) -> str:
		state = question_state(item, row)
		if state == "errored":
			return NONE_LABEL
		return _label(kind, row["actual"], state == "undecided")

	if kind in ("select", "judge"):
		matrix = confusion_matrix((_label(kind, row["expected"]), actual_label(item, row)) for item, row in pairs)
		out["confusion"] = matrix
		out["per_label"] = precision_recall_f1(matrix)
		out["macro_f1"] = macro_f1(matrix)
	else:
		errors = [(_as_float(row["expected"]), row["actual"]) for row in rows if row["abs_err"] is not None]
		numeric = [(e, a) for e, a in errors if e is not None and a is not None]
		out["mae"] = mae(numeric)
		out["n_scored"] = len(numeric)
		matrix = confusion_matrix((str(row["expected"]), actual_label(item, row)) for item, row in pairs if row["abs_err"] is None)
		if matrix:
			out["confusion"] = matrix
			out["per_label"] = precision_recall_f1(matrix)
	return out


def deployment_metrics(results: Sequence[dict], questions: dict[str, str]) -> dict:
	"""All metrics for one deployment's results. Keys: ``accuracy, macro_f1, mae, abstain_rate,
	error_rate, p50_latency_ms, p95_latency_ms, total_cost, cost_per_correct`` plus ``n_cases``,
	``per_question``, ``calibration`` and ``latency``."""
	total = len(results)
	correct_count = sum(1 for item in results if item.get("correct"))
	# Case-level counts. A case is answered only when every question was decided; undecided covers a
	# call that abstained and any call that left a question undecided. answered + abstained + errored == n_cases.
	states = [case_state(item) for item in results]
	n_answered = states.count("answered")
	n_abstained = states.count("undecided")
	n_errored = states.count("errored")
	answered_correct = sum(1 for item, state in zip(results, states) if item.get("correct") and state == "answered")
	per_question: dict[str, dict] = {}
	for question_id, kind in questions.items():
		metrics = _per_question_metrics(kind, results, question_id)
		if metrics is not None:
			per_question[question_id] = metrics
	f1_values = [m["macro_f1"] for m in per_question.values() if m.get("macro_f1") is not None]
	mae_values = [m["mae"] for m in per_question.values() if m.get("mae") is not None]
	points = []
	point_cases = set()
	n_undecided_answers = sum(
		1
		for item in results
		for row in (item.get("per_question") or {}).values()
		if question_state(item, row) == "undecided"
	)
	for item in results:
		for row in (item.get("per_question") or {}).values():
			if row.get("confidence") is not None and question_state(item, row) == "decided":
				points.append((row["confidence"], row["correct"]))
				point_cases.add(item.get("case_idx"))
	latency = latency_percentiles(item.get("latency_ms") for item in results)
	cost = cost_summary((item.get("cost") for item in results), correct_count)
	return {
		"n_cases": total,
		"n_answered": n_answered,
		"n_abstained": n_abstained,
		"n_errored": n_errored,
		"n_correct": correct_count,
		"weight_total": sum(_weight(item) for item in results),
		"accuracy": accuracy(results),
		"accuracy_unweighted": rate(correct_count, total),
		"answered_accuracy": rate(answered_correct, n_answered),
		"macro_f1": (sum(f1_values) / len(f1_values)) if f1_values else None,
		"mae": (sum(mae_values) / len(mae_values)) if mae_values else None,
		"abstain_rate": rate(n_abstained, total),
		"error_rate": rate(n_errored, total),
		"p50_latency_ms": latency["p50"],
		"p95_latency_ms": latency["p95"],
		"total_cost": cost["total_cost"],
		"cost_per_correct": cost["cost_per_correct"],
		"latency": latency,
		"mean_cost": cost["mean_cost"],
		"per_question": per_question,
		"n_undecided_answers": n_undecided_answers,
		"calibration": calibration(points) | {"n_cases": len(point_cases), "n_undecided_excluded": n_undecided_answers},
	}


def run_metrics(results: Sequence[dict], questions: dict[str, str]) -> dict:
	"""``{"by_deployment": {deployment: deployment_metrics}, "deployments": [...]}``."""
	grouped: dict[str, list[dict]] = {}
	for item in results:
		grouped.setdefault(item.get("deployment") or "", []).append(item)
	return {
		"metrics_version": METRICS_VERSION,
		"by_deployment": {dep: deployment_metrics(rows, questions) for dep, rows in grouped.items()},
		"deployments": list(grouped),
	}
