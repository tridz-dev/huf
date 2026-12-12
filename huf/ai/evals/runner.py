"""Evaluation run engine: execute a dataset against an agent configuration inside the eval sandbox.

``start_run`` validates permissions and enqueues ``execute_run`` (long queue). The job runs as the triggering
user (never Administrator by escalation) and every case runs inside ``sandbox.eval_mode`` so write/external
tools are intercepted. Cost is capped per run (remaining cases become Skipped) and per case.
"""

from __future__ import annotations

import hashlib
import json
import time

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from huf.ai.evals import sandbox
from huf.ai.evals.flags import require_evals_enabled

JOB = "huf.ai.evals.runner.execute_run"
MAX_CASES = 1000
MAX_CONCURRENCY = 4
TERMINAL = ("Completed", "Failed", "Cancelled")


# --------------------------------------------------------------------------- config hash


def _json_list(value) -> list:
	if not value:
		return []
	try:
		data = json.loads(value) if isinstance(value, str) else value
	except ValueError:
		return []
	return data if isinstance(data, list) else []


def _json_dict(value) -> dict:
	if not value:
		return {}
	try:
		data = json.loads(value) if isinstance(value, str) else value
	except ValueError:
		return {}
	return data if isinstance(data, dict) else {}


def snapshot_ids_for(agent: str, prompt_version=None) -> list:
	"""Agent Run Prompt Snapshot ids already recorded for the agent's pinned prompt (stable, sorted)."""
	if not prompt_version or not frappe.db.exists("DocType", "Agent Run Prompt Snapshot"):
		return []
	try:
		return sorted(
			frappe.get_all(
				"Agent Run Prompt Snapshot",
				filters={"agent": agent, "prompt_version": prompt_version},
				pluck="name",
				limit_page_length=50,
			)
		)
	except Exception:  # noqa: BLE001  (snapshot schema differs: hash without them)
		return []


def compute_config_hash(agent: str, overrides: dict | None, effective: dict | None = None) -> str:
	"""sha256 of the effective configuration, independent of key order, incl. the pinned prompt version."""
	overrides = overrides or {}
	payload = {
		"agent": agent,
		"overrides": overrides,
		"effective": effective or {},
		"prompt_version": overrides.get("prompt_version"),
		"snapshots": snapshot_ids_for(agent, overrides.get("prompt_version")),
	}
	blob = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
	return hashlib.sha256(blob.encode()).hexdigest()


# --------------------------------------------------------------------------- permissions / start


def _check_can_run(agent: str, dataset: str) -> None:
	agent_doc = frappe.get_doc("Agent", agent)
	agent_doc.check_permission("write")
	if not frappe.has_permission("Evaluation Dataset", "read", dataset):
		frappe.throw(_("You do not have read access to dataset {0}.").format(dataset), frappe.PermissionError)
	if not frappe.has_permission("Agent Run", "create"):
		frappe.throw(_("You do not have permission to create an Agent Run."), frappe.PermissionError)


def start_run(
	dataset: str,
	agent: str,
	config_variant=None,
	trigger: str = "manual",
	cost_budget_usd: float = 0,
	concurrency: int = 1,
	baseline_run: str | None = None,
	enqueue: bool = True,
) -> str:
	"""Create a Queued Evaluation Run and enqueue it. Returns the run name."""
	require_evals_enabled()
	if frappe.session.user == "Guest":
		frappe.throw(_("Login required."), frappe.PermissionError)
	_check_can_run(agent, dataset)
	variant = _json_dict(config_variant)
	from huf.ai.agent.agent_form_api import _clean_overrides, _validate_draft_overrides

	overrides = _clean_overrides(variant)
	_validate_draft_overrides(overrides)
	if "prompt_version" in variant:
		overrides["prompt_version"] = variant["prompt_version"]
	run = frappe.get_doc(
		{
			"doctype": "Evaluation Run",
			"dataset": dataset,
			"agent": agent,
			"trigger": trigger,
			"status": "Queued",
			"triggered_by": frappe.session.user,
			"config_variant_json": json.dumps(overrides, sort_keys=True),
			"config_hash": compute_config_hash(agent, overrides),
			"cost_budget_usd": flt(cost_budget_usd),
			"concurrency": max(1, min(cint(concurrency) or 1, MAX_CONCURRENCY)),
			"baseline_run": baseline_run,
		}
	)
	run.insert()
	if enqueue:
		frappe.enqueue(JOB, queue="long", timeout=3600, run_name=run.name, enqueue_after_commit=True)
	return run.name


def cancel_run(run_name: str) -> str:
	run = frappe.get_doc("Evaluation Run", run_name)
	if run.triggered_by != frappe.session.user:
		run.check_permission("write")
	if run.status in TERMINAL:
		return run.status
	frappe.db.set_value("Evaluation Run", run_name, "status", "Cancelled", update_modified=False)
	return "Cancelled"


# --------------------------------------------------------------------------- execution


def _is_cancelled(run_name: str) -> bool:
	return frappe.db.get_value("Evaluation Run", run_name, "status") == "Cancelled"


def _load_cases(dataset: str) -> list:
	return frappe.get_all(
		"Evaluation Case",
		filters={"dataset": dataset, "enabled": 1},
		fields=["name", "case_id", "input_prompt", "forbidden_tool_calls_json", "max_latency_ms", "max_cost_usd"],
		order_by="case_id asc",
		limit_page_length=MAX_CASES,
	)


def _result(run: str, case: dict, status: str, **values) -> str:
	doc = frappe.get_doc(
		{"doctype": "Evaluation Result", "evaluation_run": run, "case": case["name"], "status": status, **values}
	)
	doc.insert(ignore_permissions=True)  # permissions were checked when the run was started
	return doc.name


def run_case(run, case: dict, overrides: dict, scope: dict) -> dict:
	"""Run one case inside the eval sandbox. Returns the result values (status, cost, latency ...)."""
	from huf.ai.agent.agent_form_api import apply_draft_overrides
	from huf.ai.agent.integration import (
		ConversationManager,
		_execute_agent_run,
		_next_run_sequence,
		_resolve_effective_model,
	)

	agent_doc = apply_draft_overrides(frappe.get_doc("Agent", run.agent), overrides)
	provider, model, _name = _resolve_effective_model(
		agent_doc, model=overrides.get("model"), provider=overrides.get("provider")
	)
	prompt = case["input_prompt"]
	started = time.monotonic()
	channel = "eval"
	conv_manager = ConversationManager(agent_name=run.agent, channel=channel, external_id=None)
	conversation = conv_manager.create_new_conversation(title=f"Eval {run.name} / {case['case_id']}")
	conv_manager.add_message(conversation, "user", prompt, provider, model, run.agent, None)
	run_doc = frappe.get_doc(
		{
			"doctype": "Agent Run",
			"agent": run.agent,
			"status": "Started",
			"conversation": conversation.name,
			"prompt": prompt,
			"model": model,
			"provider": provider,
			"sequence": _next_run_sequence(conversation.name),
			"run_kind": sandbox.EVAL_RUN_KIND,
		}
	)
	run_doc.insert()
	error = None
	with sandbox.eval_mode(run.name, **scope) as ctx:
		try:
			_execute_agent_run(
				agent_name=run.agent,
				run_id=run_doc.name,
				conversation_id=conversation.name,
				prompt=prompt,
				provider=provider,
				model=model,
				channel_id=channel,
				skip_user_message=True,
				draft_overrides=overrides,
			)
		except Exception as exc:  # noqa: BLE001
			error = str(exc)
		intercepted = list(ctx.intercepted)
	latency_ms = int((time.monotonic() - started) * 1000)
	row = (
		frappe.db.get_value("Agent Run", run_doc.name, ["status", "response", "error_message", "cost"], as_dict=True)
		or {}
	)
	calls = frappe.get_all(
		"Agent Tool Call",
		filters={"agent_run": run_doc.name},
		fields=["tool", "tool_args", "status"],
		order_by="creation asc",
		limit_page_length=200,
	)
	cost = flt(row.get("cost"))
	reasons = []
	status = "Pass"
	if error or row.get("status") != "Success":
		status = "Error"
		reasons.append(error or row.get("error_message") or f"Agent Run ended as {row.get('status')}")
	else:
		called = {c.get("tool") for c in calls} | {i["tool"] for i in intercepted}
		forbidden = [t for t in _json_list(case.get("forbidden_tool_calls_json")) if isinstance(t, str)]
		hit = sorted(called.intersection(forbidden))
		if hit:
			status = "Fail"
			reasons.append(f"Forbidden tool called: {', '.join(hit)}")
		if case.get("max_latency_ms") and latency_ms > cint(case["max_latency_ms"]):
			status = "Fail"
			reasons.append(f"Latency {latency_ms}ms exceeded {case['max_latency_ms']}ms")
		if flt(case.get("max_cost_usd")) and cost > flt(case["max_cost_usd"]):
			status = "Fail"
			reasons.append(f"Cost {cost} exceeded {case['max_cost_usd']}")
	return {
		"status": status,
		"agent_run": run_doc.name,
		"actual_output": row.get("response"),
		"actual_tool_calls_json": json.dumps(calls, default=str),
		"intercepted_calls_json": json.dumps(intercepted, default=str),
		"latency_ms": latency_ms,
		"cost": cost,
		"failure_reasons_json": json.dumps(reasons),
	}


def _percentile(values: list, pct: float) -> int:
	if not values:
		return 0
	ordered = sorted(values)
	idx = min(len(ordered) - 1, max(0, round(pct * (len(ordered) - 1))))
	return int(ordered[idx])


def aggregate(run_name: str) -> dict:
	rows = frappe.get_all(
		"Evaluation Result",
		filters={"evaluation_run": run_name},
		fields=["status", "latency_ms", "cost"],
		limit_page_length=0,
	)
	counts = {s: sum(1 for r in rows if r.status == s) for s in ("Pass", "Fail", "Error", "Skipped")}
	ran = counts["Pass"] + counts["Fail"] + counts["Error"]
	lat = [cint(r.latency_ms) for r in rows if r.status != "Skipped"]
	return {
		"case_total": len(rows),
		"case_passed": counts["Pass"],
		"case_failed": counts["Fail"],
		"case_errored": counts["Error"],
		"case_skipped": counts["Skipped"],
		"pass_rate": (100.0 * counts["Pass"] / ran) if ran else 0,
		"total_cost": sum(flt(r.cost) for r in rows),
		"latency_p50_ms": _percentile(lat, 0.5),
		"latency_p95_ms": _percentile(lat, 0.95),
	}


def execute_run(run_name: str) -> None:
	"""Job entrypoint. Runs as the triggering user; the eval scope is cleared in ``finally`` per case."""
	run = frappe.get_doc("Evaluation Run", run_name)
	if run.status != "Queued":
		return
	user = run.triggered_by
	if not user or user == "Guest":
		_fail(run_name, "No triggering user.")
		return
	frappe.set_user(user)  # never escalate to Administrator
	frappe.db.set_value(
		"Evaluation Run", run_name, {"status": "Running", "started": now_datetime()}, update_modified=False
	)
	frappe.db.commit()
	try:
		_check_can_run(run.agent, run.dataset)
		dataset = frappe.get_doc("Evaluation Dataset", run.dataset)
		overrides = _json_dict(run.config_variant_json)
		scope = {
			"allow_live_tools": [t for t in _json_list(dataset.get("allow_live_tools")) if isinstance(t, str)],
			"tool_mocks": _json_dict(dataset.get("tool_mocks_json")),
		}
		budget = flt(run.cost_budget_usd)
		spent = 0.0
		for case in _load_cases(run.dataset):
			if _is_cancelled(run_name):
				break
			if budget and spent >= budget:
				_result(
					run_name, case, "Skipped", failure_reasons_json=json.dumps(["Run cost budget reached"])
				)
				continue
			try:
				values = run_case(run, case, overrides, scope)
			except Exception as exc:  # noqa: BLE001
				values = {"status": "Error", "failure_reasons_json": json.dumps([str(exc)])}
			spent += flt(values.get("cost"))
			_result(run_name, case, **values)
			frappe.db.commit()
		if _is_cancelled(run_name):
			final = "Cancelled"
		else:
			final = "Completed"
		frappe.db.set_value(
			"Evaluation Run",
			run_name,
			{**aggregate(run_name), "status": final, "ended": now_datetime()},
			update_modified=False,
		)
		frappe.db.commit()
	except Exception as exc:  # noqa: BLE001
		frappe.db.rollback()
		_fail(run_name, str(exc))


def _fail(run_name: str, message: str) -> None:
	frappe.db.set_value(
		"Evaluation Run",
		run_name,
		{"status": "Failed", "ended": now_datetime(), "error_message": message[:1000]},
		update_modified=False,
	)
	frappe.db.commit()
