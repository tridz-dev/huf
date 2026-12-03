"""Publication gates (T04-PR9): decide whether an Agent Config Snapshot may be published.

``check_gate(agent, snapshot)`` evaluates every enabled ``Evaluation Gate`` of the agent against completed
Evaluation Runs whose ``config_hash`` equals the snapshot's hash and that are fresher than the gate TTL.
Missing runs are started (trigger ``pre_publish``) and the report is ``pending`` until they complete.
The criteria logic (``evaluate_criteria``) is pure so it can be unit tested and reused by Flow publishing.
"""

from __future__ import annotations

import json
import re

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, now_datetime

from huf.ai.evals.flags import evals_enabled

DEFAULT_RUN_BUDGET_USD = 5.0
ACTIVE = ("Queued", "Running")


# --------------------------------------------------------------------------- parsing


def parse_datasets(value) -> list[str]:
	seen: list[str] = []
	for part in re.split(r"[\n,]", value or ""):
		part = part.strip()
		if part and part not in seen:
			seen.append(part)
	return seen


def parse_required_metrics(value, strict: bool = False) -> dict:
	if not value:
		return {}
	try:
		data = json.loads(value) if isinstance(value, str) else value
	except ValueError:
		data = None
	ok = isinstance(data, dict) and all(
		isinstance(k, str) and isinstance(v, int | float) and not isinstance(v, bool) for k, v in data.items()
	)
	if not ok:
		if strict:
			frappe.throw(_("Required Metrics must be a JSON object of metric name to minimum number."))
		return {}
	return data


# --------------------------------------------------------------------------- pure criteria


def evaluate_criteria(gate: dict, metrics: dict, baseline_pass_rate: float | None = None) -> list[dict]:
	"""Check one dataset's run metrics against a gate. Returns a list of failed checks (empty = pass).

	``gate`` keys: min_pass_rate, max_regression, max_cost_per_run, required_metrics (dict).
	``metrics``: compute_metrics()-shaped dict (pass_rate, total_cost, ...).
	"""
	failures = []
	pass_rate = flt(metrics.get("pass_rate"))
	if pass_rate < flt(gate.get("min_pass_rate")):
		failures.append(
			{"check": "min_pass_rate", "expected": flt(gate.get("min_pass_rate")), "actual": pass_rate}
		)
	max_reg = gate.get("max_regression")
	if max_reg not in (None, "") and baseline_pass_rate is not None:
		drop = flt(baseline_pass_rate) - pass_rate
		if drop > flt(max_reg):
			failures.append({"check": "max_regression", "expected": flt(max_reg), "actual": drop})
	max_cost = flt(gate.get("max_cost_per_run"))
	if max_cost > 0 and flt(metrics.get("total_cost")) > max_cost:
		failures.append(
			{"check": "max_cost_per_run", "expected": max_cost, "actual": flt(metrics.get("total_cost"))}
		)
	for name, minimum in (gate.get("required_metrics") or {}).items():
		actual = metrics.get(name)
		if actual is None or flt(actual) < flt(minimum):
			failures.append({"check": f"metric:{name}", "expected": minimum, "actual": actual})
	return failures


def format_report(report: dict) -> str:
	lines = []
	for g in report.get("gates") or []:
		for d in g.get("datasets") or []:
			for f in d.get("failures") or []:
				lines.append(
					f"{frappe.utils.escape_html(g['gate'])} / {frappe.utils.escape_html(d['dataset'])}: "
					f"{frappe.utils.escape_html(f['check'])} expected {f['expected']}, got {f['actual']}"
				)
	if report.get("reason"):
		lines.append(frappe.utils.escape_html(report["reason"]))
	return "<br>".join(lines)


# --------------------------------------------------------------------------- run lookup


def _latest_run(agent: str, dataset: str, config_hash: str, statuses, since=None):
	filters = {
		"agent": agent,
		"dataset": dataset,
		"config_hash": config_hash,
		"status": ["in", list(statuses)],
	}
	if since is not None:
		filters["ended"] = [">=", since]
	rows = frappe.get_all(
		"Evaluation Run",
		filters=filters,
		fields=["name", "pass_rate", "total_cost", "status"],
		order_by="creation desc",
		limit_page_length=1,
	)
	return rows[0] if rows else None


def _run_metrics(run) -> dict:
	from huf.ai.evals.metrics import compute_metrics, load_results

	metrics = compute_metrics(load_results(run.name))
	# Aggregates stored on the run are authoritative for pass rate / cost.
	metrics["pass_rate"] = flt(run.pass_rate)
	metrics["total_cost"] = flt(run.total_cost)
	return metrics


def _start_gate_run(agent: str, dataset: str, config_hash: str, budget: float) -> str:
	from huf.ai.evals import runner

	name = runner.start_run(
		dataset, agent, trigger="pre_publish", cost_budget_usd=budget or DEFAULT_RUN_BUDGET_USD, enqueue=False
	)
	# Tie the run to the candidate snapshot so later checks can reuse it.
	frappe.db.set_value("Evaluation Run", name, "config_hash", config_hash, update_modified=False)
	frappe.enqueue(runner.JOB, queue="long", timeout=3600, run_name=name, enqueue_after_commit=True)
	return name


def _baseline_pass_rate(agent: str, dataset: str) -> float | None:
	published = frappe.db.get_value("Agent", agent, "published_snapshot")
	if not published:
		return None
	base_hash = frappe.db.get_value("Agent Config Snapshot", published, "config_hash")
	run = base_hash and _latest_run(agent, dataset, base_hash, ("Completed",))
	return flt(run.pass_rate) if run else None


# --------------------------------------------------------------------------- entry point


def check_gate(agent: str, snapshot, start_missing: bool = True) -> dict:
	"""Evaluate all enabled gates for ``agent`` against ``snapshot`` (doc or name).

	Report status: ``pass`` (all gates pass or only warn gates fail), ``fail`` (a block gate failed),
	``pending`` (runs still queued/running). Fails closed when gates exist but evals are disabled.
	"""
	if isinstance(snapshot, str):
		snapshot = frappe.get_doc("Agent Config Snapshot", snapshot)
	config_hash = snapshot.config_hash
	gates = frappe.get_all(
		"Evaluation Gate",
		filters={"agent": agent, "enabled": 1},
		fields=[
			"name",
			"mode",
			"datasets",
			"min_pass_rate",
			"max_regression",
			"max_cost_per_run",
			"gate_ttl_hours",
			"required_metrics",
		],
		order_by="creation asc",
	)
	report = {"status": "pass", "config_hash": config_hash, "gates": [], "warnings": []}
	if not gates:
		return report
	if not evals_enabled():
		report.update(
			status="fail", reason=_("Evaluation gates exist but evaluations are disabled on this site.")
		)
		return report

	pending = blocked = False
	for gate in gates:
		spec = dict(gate, required_metrics=parse_required_metrics(gate.required_metrics))
		since = add_to_date(now_datetime(), hours=-(cint(gate.gate_ttl_hours) or 24))
		entry = {"gate": gate.name, "mode": gate.mode, "datasets": []}
		for dataset in parse_datasets(gate.datasets):
			row = {"dataset": dataset, "failures": []}
			run = _latest_run(agent, dataset, config_hash, ("Completed",), since)
			if not run:
				active = _latest_run(agent, dataset, config_hash, ACTIVE)
				if active:
					row.update(status="pending", run=active.name)
				elif start_missing:
					row.update(
						status="pending",
						run=_start_gate_run(agent, dataset, config_hash, flt(gate.max_cost_per_run)),
					)
				else:
					row.update(
						status="fail",
						failures=[{"check": "run", "expected": "completed run", "actual": None}],
					)
				pending = pending or row["status"] == "pending"
			else:
				row["run"] = run.name
				row["failures"] = evaluate_criteria(
					spec, _run_metrics(run), _baseline_pass_rate(agent, dataset)
				)
				row["status"] = "fail" if row["failures"] else "pass"
			entry["datasets"].append(row)
		entry["status"] = (
			"pending"
			if any(d["status"] == "pending" for d in entry["datasets"])
			else "fail"
			if any(d["status"] == "fail" for d in entry["datasets"])
			else "pass"
		)
		if entry["status"] == "fail":
			if gate.mode == "warn":
				report["warnings"].append(gate.name)
			else:
				blocked = True
		report["gates"].append(entry)

	report["status"] = "fail" if blocked else "pending" if pending else "pass"
	return report
