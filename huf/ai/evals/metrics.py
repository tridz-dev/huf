"""Per-run evaluation metrics and baseline regression comparison.

The math is pure (``compute_metrics``, ``regression_delta``) and takes plain result dicts; the DB readers
(``load_results``, ``feedback_rate``, ``run_metrics``) only gather inputs. Result dicts carry ``case_id``,
``status``, ``latency_ms``, ``cost``, optional ``tags`` (comma string or list) and ``assertions`` (the list of
``AssertionResult.as_dict()`` stored in ``Evaluation Result.metrics_json["assertions"]``).
"""

from __future__ import annotations

import json

import frappe
from frappe.utils import flt

DEFAULT_REGRESSION_THRESHOLD = 5.0  # percentage points of pass_rate
TOOL_KINDS = ("tool_called", "tool_not_called", "tool_args_match", "tool_order")
RAN = ("Pass", "Fail", "Error")


def percentile(values: list, pct: float) -> int:
	if not values:
		return 0
	ordered = sorted(values)
	return int(ordered[min(len(ordered) - 1, max(0, round(pct * (len(ordered) - 1))))])


def _tags(value) -> list:
	if isinstance(value, str):
		value = value.split(",")
	return sorted({str(t).strip() for t in (value or []) if str(t).strip()})


def _rate(passed: int, total: int) -> float:
	return round(100.0 * passed / total, 2) if total else 0.0


def compute_metrics(results: list) -> dict:
	ran = [r for r in results if r.get("status") in RAN]
	passed = [r for r in ran if r["status"] == "Pass"]
	by_tag: dict[str, list] = {}
	for r in ran:
		for tag in _tags(r.get("tags")):
			by_tag.setdefault(tag, []).append(r)
	tool_total = tool_ok = 0
	for r in ran:
		for a in r.get("assertions") or []:
			if a.get("kind") in TOOL_KINDS:
				tool_total += 1
				tool_ok += 1 if a.get("passed") else 0
	lat = [int(r.get("latency_ms") or 0) for r in ran]
	cost = sum(flt(r.get("cost")) for r in results)
	return {
		"case_total": len(results),
		"ran": len(ran),
		"pass_rate": _rate(len(passed), len(ran)),
		"pass_rate_by_tag": {
			t: _rate(sum(1 for r in rs if r["status"] == "Pass"), len(rs)) for t, rs in sorted(by_tag.items())
		},
		"tool_selection_accuracy": _rate(tool_ok, tool_total) if tool_total else None,
		"latency_p50_ms": percentile(lat, 0.5),
		"latency_p95_ms": percentile(lat, 0.95),
		"total_cost": cost,
		"avg_cost": cost / len(ran) if ran else 0.0,
	}


def regression_delta(current: list, baseline: list, threshold: float | None = None) -> dict:
	"""Compare two result lists. ``regressed`` when pass_rate drops by more than ``threshold`` points or any
	case that passed in the baseline does not pass now. Cases absent from either side are ignored."""
	threshold = DEFAULT_REGRESSION_THRESHOLD if threshold is None else flt(threshold)
	cur = {r["case_id"]: r["status"] for r in current if r.get("case_id") and r.get("status") != "Skipped"}
	base = {r["case_id"]: r["status"] for r in baseline if r.get("case_id") and r.get("status") != "Skipped"}
	newly_failing = sorted(c for c, s in base.items() if s == "Pass" and c in cur and cur[c] != "Pass")
	newly_passing = sorted(c for c, s in cur.items() if s == "Pass" and c in base and base[c] != "Pass")
	cur_rate = compute_metrics(current)["pass_rate"]
	base_rate = compute_metrics(baseline)["pass_rate"]
	drop = round(base_rate - cur_rate, 2)
	return {
		"pass_rate_delta": round(cur_rate - base_rate, 2),
		"threshold": threshold,
		"newly_failing": newly_failing,
		"newly_passing": newly_passing,
		"regressed": drop > threshold or bool(newly_failing),
	}


# --------------------------------------------------------------------------- DB readers


def load_results(run_name: str) -> list:
	rows = frappe.get_all(
		"Evaluation Result",
		filters={"evaluation_run": run_name},
		fields=["name", "case", "status", "latency_ms", "cost", "metrics_json"],
		limit_page_length=0,
	)
	cases = {
		c.name: c
		for c in frappe.get_all(
			"Evaluation Case",
			filters={"name": ["in", [r.case for r in rows] or [""]]},
			fields=["name", "case_id", "tags"],
			limit_page_length=0,
		)
	}
	out = []
	for r in rows:
		case = cases.get(r.case) or {}
		try:
			metrics = json.loads(r.metrics_json) if r.metrics_json else {}
		except ValueError:
			metrics = {}
		out.append(
			{
				"case_id": case.get("case_id") or r.case,
				"status": r.status,
				"latency_ms": r.latency_ms,
				"cost": r.cost,
				"tags": case.get("tags"),
				"assertions": (metrics or {}).get("assertions") or [],
			}
		)
	return out


def feedback_rate(agent: str, start=None, end=None, config_hash: str | None = None) -> dict:
	"""Thumbs-up share of Agent Run Feedback for ``agent`` in the window. Reported separately from pass/fail."""
	filters: dict = {"agent": agent, "feedback": ["in", ["Thumbs Up", "Thumbs Down"]]}
	if start and end:
		filters["creation"] = ["between", [start, end]]
	elif start:
		filters["creation"] = [">=", start]
	rows = frappe.get_all("Agent Run Feedback", filters=filters, pluck="feedback", limit_page_length=0)
	up = sum(1 for f in rows if f == "Thumbs Up")
	return {
		"config_hash": config_hash,
		"thumbs_up": up,
		"thumbs_down": len(rows) - up,
		"total": len(rows),
		"feedback_rate": _rate(up, len(rows)) if rows else None,
	}


def run_metrics(run_name: str, threshold: float | None = None) -> dict:
	"""Metrics for one Evaluation Run, incl. feedback rate and the regression delta vs its ``baseline_run``."""
	run = frappe.get_doc("Evaluation Run", run_name)
	run.check_permission("read")
	results = load_results(run_name)
	out = compute_metrics(results)
	out["feedback"] = feedback_rate(run.agent, run.started, run.ended, run.config_hash)
	if run.baseline_run:
		frappe.get_doc("Evaluation Run", run.baseline_run).check_permission("read")
		out["regression"] = regression_delta(results, load_results(run.baseline_run), threshold)
		out["regression"]["baseline_run"] = run.baseline_run
	return out
