"""Compare eval runs: metric deltas against the first run and per-case result flips."""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _

from huf.ai.decision.evaluation.runner import _as_list, get_eval_run


COMPARE_KEYS = (
	"accuracy",
	"macro_f1",
	"mae",
	"abstain_rate",
	"error_rate",
	"p50_latency_ms",
	"p95_latency_ms",
	"total_cost",
	"cost_per_correct",
)


def _delta(base: float | None, value: float | None) -> float | None:
	if base is None or value is None:
		return None
	return value - base


def compare_runs_data(runs: list[dict]) -> dict:
	"""Pure comparison of already-loaded ``get_eval_run`` payloads (first run is the baseline)."""
	rows = []
	baseline_by_dep = {dep: m for dep, m in (runs[0]["metrics"].get("by_deployment") or {}).items()}
	baseline_first = next(iter(baseline_by_dep.values()), {})
	for index, run in enumerate(runs):
		for dep, dep_metrics in (run["metrics"].get("by_deployment") or {}).items():
			base = baseline_by_dep.get(dep, baseline_first)
			rows.append(
				{
					"run": run["name"],
					"deployment": dep,
					"policy_version": run["policy_version"],
					"metrics": {key: dep_metrics.get(key) for key in COMPARE_KEYS}
					| {"n_cases": dep_metrics.get("n_cases")},
					"deltas": None
					if index == 0 and base is dep_metrics
					else {key: _delta(base.get(key), dep_metrics.get(key)) for key in COMPARE_KEYS},
				}
			)

	fingerprints = {run["set_fingerprint"] for run in runs}
	same_set = len({run["eval_set"] for run in runs}) == 1
	fingerprint_match = same_set and len(fingerprints) == 1

	verdicts: dict[tuple[int, str], dict[str, bool]] = {}
	for run in runs:
		for result in run["results"]:
			verdicts.setdefault((result["case_idx"], result["deployment"]), {})[run["name"]] = result[
				"correct"
			]
	case_diffs = []
	if fingerprint_match:
		for (case_idx, dep), by_run in sorted(verdicts.items()):
			if len(by_run) == len(runs) and len(set(by_run.values())) > 1:
				case_diffs.append({"case_idx": case_idx, "deployment": dep, "by_run": by_run})
	return {
		"runs": [
			{
				"name": run["name"],
				"eval_set": run["eval_set"],
				"policy_version": run["policy_version"],
				"deployments": run["deployments"],
				"status": run["status"],
				"finished_at": run["finished_at"],
			}
			for run in runs
		],
		"rows": rows,
		"same_set": same_set,
		"fingerprint_match": fingerprint_match,
		"case_diffs": case_diffs,
	}


def compare_eval_runs(names: Any) -> dict:
	"""Compare 2 to 4 runs. Deltas are relative to the first run."""
	run_names = [str(item) for item in _as_list(names)]
	if not 2 <= len(run_names) <= 4:
		frappe.throw(_("Pick between 2 and 4 runs to compare."), frappe.ValidationError)
	loaded = []
	for name in run_names:
		payload = get_eval_run(name)
		payload["set_fingerprint"] = frappe.db.get_value("Decision Eval Run", name, "set_fingerprint")
		loaded.append(payload)
	return compare_runs_data(loaded)
