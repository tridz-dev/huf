"""Recompute a finished eval run from the Decision Calls it made.

Runs stored before the abstention flag existed hold thresholded actuals. Each answered result is
re-scored from its linked call's stored answers; a result without them is marked not recomputable
and kept out of the metrics. Capability checks live on ``runner.recompute_eval_run_metrics``.
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from huf.ai.decision.evaluation import datasets, metrics, runner
from huf.ai.decision.evaluation.counts import NOT_RECOMPUTABLE


def _stored_answers(call_name: str | None) -> dict | None:
	"""``{question_id: {value, probabilities, confidence}}`` from a Decision Call, or ``None`` when
	the call or its answers are missing. Accepts the bare-value shape older calls stored."""
	if not call_name:
		return None
	raw = frappe.db.get_value("Decision Call", call_name, "answer_json")
	if not raw:
		return None
	try:
		stored = json.loads(raw)
	except ValueError:
		return None
	if not isinstance(stored, dict) or not stored:
		return None
	out = {}
	for question_id, answer in stored.items():
		if isinstance(answer, dict):
			out[question_id] = {
				"kind": answer.get("kind"),
				"value": answer.get("value"),
				"probabilities": answer.get("probabilities"),
				"confidence": answer.get("confidence"),
			}
		else:
			out[question_id] = {"value": answer, "probabilities": None, "confidence": None}
	return out


def _rescore_row(row: Any, questions: dict[str, str]) -> bool:
	"""Re-derive one answered result from its Decision Call. Returns False when it cannot be rebuilt
	(the row is then marked ``not_recomputable``); True when it was rescored in place."""
	try:
		stored = json.loads(row.per_question_json) if row.per_question_json else {}
	except ValueError:
		stored = {}
	answers = _stored_answers(row.decision_call)
	if answers is None or not isinstance(stored, dict) or not stored:
		row.outcome = NOT_RECOMPUTABLE
		row.error_code = NOT_RECOMPUTABLE
		return False
	expected = {question_id: item.get("expected") for question_id, item in stored.items()}
	scored = metrics.score_case(expected, answers, questions)
	row.outcome = "answered"
	row.error_code = None
	row.correct = 1 if scored["correct"] else 0
	row.score = scored["score"]
	row.per_question_json = json.dumps(scored["per_question"], ensure_ascii=False)
	return True


def recompute_run(name: str) -> dict:
	"""Rebuild a finished run's results and aggregates from the stored Decision Call answers with
	the current metric definitions. Needs ``decision.author``.

	Each answered result is re-scored from its linked call's stored answers (kind, value,
	probability), so runs stored before the abstention flag existed are repaired. A result whose call
	or answers are missing is marked ``not_recomputable`` and left out of the metrics. The response
	says how many results were repaired and how many were unrecoverable."""
	doc = frappe.get_doc("Decision Eval Run", name)
	if doc.status in ("Queued", "Running"):
		frappe.throw(_("A run that is still going cannot be recomputed."))
	questions = datasets.questions_for_policy(doc.policy, doc.policy_version_doc)
	weights = runner._case_weights(doc)
	repaired = unrecoverable = unchanged = 0
	for row in doc.results or []:
		if row.outcome not in ("answered", NOT_RECOMPUTABLE, None, ""):
			unchanged += 1
			continue
		before = (row.outcome or "answered", bool(row.correct), row.per_question_json)
		if _rescore_row(row, questions):
			after = (row.outcome, bool(row.correct), row.per_question_json)
			if before != after:
				repaired += 1
			else:
				unchanged += 1
		else:
			unrecoverable += 1
	computed = metrics.run_metrics(runner._metric_results(doc, weights), questions)
	computed["n_not_recomputable"] = unrecoverable
	doc.metrics_json = json.dumps(computed)
	doc.save(ignore_permissions=True)
	frappe.db.commit()
	note = ""
	if unrecoverable:
		note = _(
			"{0} result(s) have no stored Decision Call answers to rebuild from and are excluded from the metrics."
		).format(unrecoverable)
	return {
		"eval_run": doc.name,
		"metrics_version": computed["metrics_version"],
		"metrics": computed,
		"repaired": repaired,
		"unchanged": unchanged,
		"unrecoverable": unrecoverable,
		"note": note,
	}
