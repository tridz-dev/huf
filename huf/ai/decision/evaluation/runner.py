"""Eval runner: run a policy over a labelled set on one or more deployments, score, compare.

Every call goes through ``service.run_policy`` in ``Manual`` mode, pinned to one deployment. The
runner never calls an agent surface, flow router or any other code that applies a decision, so a
run has no side effects beyond its own Decision Call and Decision Eval Run rows.

These functions are capability-agnostic; ``huf.ai.decision.api.eval_sets`` gates them.
"""

from __future__ import annotations

import json
import time
from typing import Any

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.decision import service
from huf.ai.decision.evaluation import datasets, metrics
from huf.ai.decision.evaluation.counts import NOT_RECOMPUTABLE, failure_kind
from huf.ai.decision.types import CandidateSource, DecisionOrigin, Option

#: ``Decision Call.origin_type`` for eval calls; each call is also linked through ``eval_run``.
EVAL_ORIGIN_TYPE = "Eval"
EVAL_SURFACE = "Evaluation"
EVAL_RESOLVER_ID = "eval_set"

MAX_CASES = 500
MAX_DEPLOYMENTS = 5
SAVE_EVERY = 25
JOB_TIMEOUT = 3600

ACTIVE_STATUSES = ("Queued", "Running")


def _as_list(value: Any) -> list:
	if isinstance(value, str):
		value = json.loads(value) if value.strip() else []
	return list(value or [])


# -- Starting a run --------------------------------------------------------------------------


def _resolve_version(policy: str, policy_version: int | None) -> tuple[str, int]:
	"""``(version docname, version number)`` for a requested number, else the current one."""
	if policy_version is None:
		name = frappe.db.get_value("Decision Policy", policy, "current_version")
		if not name:
			frappe.throw(
				_("Policy {0} has no published version to evaluate.").format(policy), frappe.ValidationError
			)
	else:
		try:
			number = int(policy_version)
		except (TypeError, ValueError):
			frappe.throw(_("policy_version must be a version number."), frappe.ValidationError)
		name = frappe.db.get_value(
			"Decision Policy Version", {"policy": policy, "version_number": number}, "name"
		)
		if not name:
			frappe.throw(_("Policy {0} has no version {1}.").format(policy, number), frappe.ValidationError)
	row = frappe.db.get_value("Decision Policy Version", name, ["status", "version_number"], as_dict=True)
	if not row or row.status not in ("Published", "Retired"):
		frappe.throw(
			_("Policy version {0} must be Published or Retired to evaluate.").format(name),
			frappe.ValidationError,
		)
	return name, int(row.version_number)


def start_eval_run(eval_set: str, deployments: Any, policy_version: int | None = None) -> dict:
	"""Validate, create a Queued run and enqueue it. Returns ``{"eval_run": name}``."""
	deployment_names = [str(item) for item in _as_list(deployments)]
	if not deployment_names:
		frappe.throw(_("Pick at least one deployment."), frappe.ValidationError)
	if len(set(deployment_names)) != len(deployment_names):
		frappe.throw(_("Each deployment can be picked once."), frappe.ValidationError)
	if len(deployment_names) > MAX_DEPLOYMENTS:
		frappe.throw(
			_("At most {0} deployments can be compared in one run.").format(MAX_DEPLOYMENTS),
			frappe.ValidationError,
		)
	for name in deployment_names:
		enabled = frappe.db.get_value("Decision Deployment", name, "enabled")
		if enabled is None:
			frappe.throw(_("Deployment {0} does not exist.").format(name), frappe.ValidationError)
		if not enabled:
			frappe.throw(_("Deployment {0} is disabled.").format(name), frappe.ValidationError)

	if not service.is_runtime_enabled():
		frappe.throw(
			_("Decision runtime is disabled. Enable it before starting an evaluation."),
			frappe.ValidationError,
		)

	set_doc = frappe.get_doc("Decision Eval Set", eval_set)
	cases = list(set_doc.cases or [])
	if not cases:
		frappe.throw(_("The eval set has no cases."), frappe.ValidationError)
	if len(cases) > MAX_CASES:
		frappe.throw(
			_("An eval run can hold at most {0} cases; this set has {1}.").format(MAX_CASES, len(cases)),
			frappe.ValidationError,
		)

	version_doc, version_number = _resolve_version(set_doc.policy, policy_version)

	run = frappe.get_doc(
		{
			"doctype": "Decision Eval Run",
			"eval_set": set_doc.name,
			"policy": set_doc.policy,
			"policy_version": version_number,
			"policy_version_doc": version_doc,
			"deployments": json.dumps(deployment_names),
			"status": "Queued",
			"progress_done": 0,
			"progress_total": len(cases) * len(deployment_names),
			"set_fingerprint": datasets.set_fingerprint(cases),
		}
	).insert(ignore_permissions=True)

	frappe.enqueue(
		"huf.ai.decision.evaluation.runner.execute_eval_run",
		queue="long",
		timeout=JOB_TIMEOUT,
		enqueue_after_commit=True,
		run=run.name,
		user=frappe.session.user,
	)
	return {"eval_run": run.name}


# -- Executing a run -------------------------------------------------------------------------


def _answers_payload(response: Any) -> dict:
	out = {}
	for question_id, answer in (response.answers or {}).items():
		out[question_id] = {
			"value": answer.value,
			"probabilities": dict(answer.probabilities) if answer.probabilities else None,
			"confidence": answer.confidence,
		}
	return out


def _candidates(case: Any) -> tuple[tuple[Option, ...], CandidateSource | None, str | None]:
	raw = json.loads(case.candidates_json) if case.candidates_json else []
	options = tuple(Option(id=str(item["id"]), description=str(item.get("description", ""))) for item in raw)
	if options:
		return options, CandidateSource.MODEL_SUPPLIED_CANDIDATES, EVAL_RESOLVER_ID
	return (), CandidateSource.POLICY_OPTIONS, None


def _run_one(
	run_doc: Any, case: Any, case_idx: int, deployment: str, questions: dict[str, str]
) -> tuple[dict, dict]:
	"""Run one case on one deployment. Returns ``(child row values, metric result)``."""
	expected = json.loads(case.expected_json)
	started = time.monotonic()
	call_name = None
	answers: dict = {}
	latency_ms: float | None = None
	cost: float | None = None
	outcome = "answered"
	error_code = None
	try:
		options, source, resolver = _candidates(case)
		result = service.run_policy(
			policy=run_doc.policy,
			state=datasets.expand_dotted_state(json.loads(case.state_json)),
			candidates=options,
			candidate_source=source,
			candidate_resolver_id=resolver,
			mode=service.MODE_MANUAL,
			surface=EVAL_SURFACE,
			origin=DecisionOrigin(origin_type=EVAL_ORIGIN_TYPE, owner_user=frappe.session.user),
			policy_version=run_doc.policy_version_doc,
			pinned_deployment=deployment,
		)
		call_name = result.decision_call
		status = getattr(result.status, "value", result.status)
		response = result.response
		if status == service.DISABLED:
			raise _RuntimeDisabled()
		if call_name:
			frappe.db.set_value("Decision Call", call_name, "eval_run", run_doc.name, update_modified=False)
			recorded = frappe.db.get_value("Decision Call", call_name, ["latency_ms", "cost"], as_dict=True)
			if recorded:
				latency_ms, cost = recorded.latency_ms, recorded.cost
		if response is not None:
			if latency_ms is None:
				latency_ms = response.latency_ms
			if cost is None:
				cost = response.usage.measured_cost
			answers = _answers_payload(response)
		if status != "success":
			outcome = "error"
			error_code = (response.error_code if response is not None else None) or str(status)
			answers = {}
		elif result.fallback_action or not answers:
			outcome = "abstained"
	except _RuntimeDisabled:
		raise
	except Exception as exc:
		frappe.log_error(title="Decision eval call failed", message=frappe.get_traceback())
		outcome = "error"
		error_code = type(exc).__name__[:140]
	if latency_ms is None:
		latency_ms = (time.monotonic() - started) * 1000

	scored = metrics.score_case(expected, answers if outcome == "answered" else None, questions)
	row = {
		"case_idx": case_idx,
		"deployment": deployment,
		"outcome": outcome,
		"correct": 1 if scored["correct"] else 0,
		"score": scored["score"],
		"latency_ms": int(round(latency_ms or 0)),
		"cost": cost or 0,
		"decision_call": call_name,
		"error_code": error_code,
		"answer_json": json.dumps(answers, ensure_ascii=False) if answers else "",
		"per_question_json": json.dumps(scored["per_question"], ensure_ascii=False),
	}
	result_row = {
		"case_idx": case_idx,
		"deployment": deployment,
		"weight": case.weight if case.weight is not None else 1.0,
		"outcome": outcome,
		"correct": scored["correct"],
		"per_question": scored["per_question"],
		"latency_ms": latency_ms,
		"cost": cost,
	}
	return row, result_row


class _RuntimeDisabled(Exception):
	pass


def _is_cancelled(run: str) -> bool:
	return frappe.db.get_value("Decision Eval Run", run, "status") == "Cancelled"


def execute_eval_run(run: str, user: str | None = None) -> None:
	"""Background job body. Never raises: failures are recorded on the run."""
	if user:
		frappe.set_user(user)
	run_doc = frappe.get_doc("Decision Eval Run", run)
	if run_doc.status != "Queued":
		return
	try:
		_execute(run_doc)
	except _RuntimeDisabled:
		_fail(run_doc.name, _("The decision runtime was disabled during the run."))
	except Exception:
		frappe.log_error(title="Decision eval run failed", message=frappe.get_traceback())
		_fail(run_doc.name, _("The run stopped on an unexpected error. See the error log."))


def _fail(run: str, message: str) -> None:
	frappe.db.rollback()
	doc = frappe.get_doc("Decision Eval Run", run)
	doc.status = "Failed"
	doc.error = str(message)[:500]
	doc.finished_at = now_datetime()
	doc.metrics_json = json.dumps(_metrics_for(doc))
	doc.save(ignore_permissions=True)
	frappe.db.commit()


def _metrics_for(doc: Any) -> dict:
	questions = datasets.questions_for_policy(doc.policy, doc.policy_version_doc)
	return metrics.run_metrics(_metric_results(doc), questions)


def _case_weights(doc: Any) -> dict[int, float]:
	"""Case weights from the eval set, only while its cases are what the run saw."""
	if not frappe.db.exists("Decision Eval Set", doc.eval_set):
		return {}
	set_doc = frappe.get_doc("Decision Eval Set", doc.eval_set)
	if datasets.set_fingerprint(set_doc.cases) != (doc.set_fingerprint or ""):
		return {}
	return {idx: (case.weight if case.weight is not None else 1.0) for idx, case in enumerate(set_doc.cases or [])}


def _metric_results(doc: Any, weights: dict[int, float] | None = None) -> list[dict]:
	"""Result dicts for the metrics; results that could not be recomputed stay out."""
	return [
		_row_to_result(row, doc, weights) for row in doc.results or [] if row.outcome != NOT_RECOMPUTABLE
	]


@frappe.whitelist(methods=["POST"])
def recompute_eval_run_metrics(name: str) -> dict:
	"""Rebuild a finished run's results and aggregates from its stored Decision Call answers. Needs
	``decision.author``; see ``recompute.recompute_run``."""
	from huf.ai.decision.api.common import require_capability
	from huf.ai.decision.evaluation import recompute

	require_capability("decision.author")
	return recompute.recompute_run(name)


def _row_to_result(row: Any, doc: Any, weights: dict[int, float] | None = None) -> dict:
	try:
		per_question = json.loads(row.per_question_json) if row.per_question_json else {}
	except ValueError:
		per_question = {}
	return {
		"case_idx": row.case_idx,
		"deployment": row.deployment,
		"weight": (weights or {}).get(row.case_idx, 1.0),
		"outcome": row.outcome or "answered",
		"correct": bool(row.correct),
		"per_question": per_question,
		"latency_ms": row.latency_ms,
		"cost": row.cost,
	}


def _execute(run_doc: Any) -> None:
	set_doc = frappe.get_doc("Decision Eval Set", run_doc.eval_set)
	cases = list(set_doc.cases or [])
	deployments = [str(item) for item in json.loads(run_doc.deployments or "[]")]
	questions = datasets.questions_for_policy(run_doc.policy, run_doc.policy_version_doc)

	run_doc.status = "Running"
	run_doc.started_at = now_datetime()
	run_doc.save(ignore_permissions=True)
	frappe.db.commit()

	collected: list[dict] = []
	done = 0
	for case_idx, case in enumerate(cases):
		if _is_cancelled(run_doc.name):
			break
		for deployment in deployments:
			row, result = _run_one(run_doc, case, case_idx, deployment, questions)
			run_doc.append("results", row)
			collected.append(result)
			done += 1
		run_doc.progress_done = done
		if (case_idx + 1) % SAVE_EVERY == 0:
			run_doc.metrics_json = json.dumps(metrics.run_metrics(collected, questions))
			_save_progress(run_doc)

	run_doc.progress_done = done
	run_doc.metrics_json = json.dumps(metrics.run_metrics(collected, questions))
	run_doc.finished_at = now_datetime()
	# A cancel that arrived mid-case must stay Cancelled.
	run_doc.status = "Cancelled" if _is_cancelled(run_doc.name) else "Done"
	run_doc.save(ignore_permissions=True)
	frappe.db.commit()


def _save_progress(run_doc: Any) -> None:
	"""Persist progress without letting a concurrent cancel be overwritten."""
	current = frappe.db.get_value("Decision Eval Run", run_doc.name, "status")
	run_doc.status = current if current == "Cancelled" else "Running"
	run_doc.save(ignore_permissions=True)
	frappe.db.commit()


def cancel_eval_run(run: str) -> dict:
	"""Stop a Queued or Running run after the case in flight. Done runs are unchanged."""
	status = frappe.db.get_value("Decision Eval Run", run, "status")
	if status is None:
		frappe.throw(_("Eval run {0} does not exist.").format(run), frappe.DoesNotExistError)
	if status in ACTIVE_STATUSES:
		frappe.db.set_value("Decision Eval Run", run, "status", "Cancelled")
		frappe.db.commit()
		status = "Cancelled"
	return {"eval_run": run, "status": status}


# -- Reading and comparing -------------------------------------------------------------------


def _case_summary(case: Any) -> dict:
	def load(raw: Any) -> Any:
		try:
			return json.loads(raw) if raw else None
		except ValueError:
			return None

	return {
		"state": load(case.state_json),
		"expected": load(case.expected_json),
		"candidates": load(case.candidates_json),
		"tags": case.tags or "",
		"weight": case.weight if case.weight is not None else 1.0,
	}


def get_eval_run(name: str) -> dict:
	"""Run header, metrics, per-call results and the case labels needed to read failures."""
	doc = frappe.get_doc("Decision Eval Run", name)
	set_doc = (
		frappe.get_doc("Decision Eval Set", doc.eval_set)
		if frappe.db.exists("Decision Eval Set", doc.eval_set)
		else None
	)
	cases = [_case_summary(case) for case in (set_doc.cases if set_doc else [])]
	set_changed = bool(set_doc) and datasets.set_fingerprint(set_doc.cases) != (doc.set_fingerprint or "")

	try:
		run_metrics = (
			json.loads(doc.metrics_json) if doc.metrics_json else {"by_deployment": {}, "deployments": []}
		)
	except ValueError:
		run_metrics = {"by_deployment": {}, "deployments": []}

	results = []
	for row in doc.results or []:
		try:
			per_question = json.loads(row.per_question_json) if row.per_question_json else {}
			answer = json.loads(row.answer_json) if row.answer_json else {}
		except ValueError:
			per_question, answer = {}, {}
		results.append(
			{
				"case_idx": row.case_idx,
				"deployment": row.deployment,
				"outcome": row.outcome or "answered",
				"correct": bool(row.correct),
				"score": row.score,
				"latency_ms": row.latency_ms,
				"cost": row.cost,
				"decision_call": row.decision_call,
				"error_code": row.error_code,
				"answer": answer,
				"per_question": per_question,
				"failure_kind": failure_kind(
					{"outcome": row.outcome or "answered", "correct": bool(row.correct), "per_question": per_question}
				),
				"not_recomputable": row.outcome == NOT_RECOMPUTABLE,
			}
		)
	return {
		"name": doc.name,
		"eval_set": doc.eval_set,
		"policy": doc.policy,
		"policy_version": doc.policy_version,
		"deployments": json.loads(doc.deployments or "[]"),
		"status": doc.status,
		"started_at": str(doc.started_at) if doc.started_at else None,
		"finished_at": str(doc.finished_at) if doc.finished_at else None,
		"progress": {"done": doc.progress_done or 0, "total": doc.progress_total or 0},
		"error": doc.error,
		"set_changed": set_changed,
		"metrics": run_metrics,
		"results": results,
		"cases": cases,
	}
