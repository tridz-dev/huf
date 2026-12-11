"""Decision Runtime API: evaluation sets, runs and comparison (contract 2.7).

Every function checks ``decision.author`` first (starting a run also needs ``decision.run``).
Reads go through ``frappe.get_doc`` / ``frappe.get_list``; writes use ``ignore_permissions`` only
after the capability check, because the capability is the access rule for this feature.
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from huf.ai.decision.api.common import _json_arg, require_capability

_CASE_FIELDS = (
	"state_json",
	"candidates_json",
	"expected_json",
	"tags",
	"weight",
	"label_source_ref",
	"note",
)


def _text(value: Any) -> str:
	if value is None:
		return ""
	if isinstance(value, str):
		return value
	return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _case_row(raw: Any) -> dict:
	"""Normalise one case from the UI: accept ``state``/``expected``/``candidates`` objects too."""
	if not isinstance(raw, dict):
		frappe.throw(_("Each case must be an object."), frappe.ValidationError)
	row = {key: raw.get(key) for key in _CASE_FIELDS}
	for short, long_key in (
		("state", "state_json"),
		("candidates", "candidates_json"),
		("expected", "expected_json"),
	):
		if row.get(long_key) in (None, "") and raw.get(short) not in (None, ""):
			row[long_key] = raw[short]
	for key in ("state_json", "candidates_json", "expected_json"):
		row[key] = _text(row.get(key))
	row["weight"] = 1.0 if row.get("weight") in (None, "") else float(row["weight"])
	row["tags"] = row.get("tags") or ""
	return row


def _serialize_set(doc: Any) -> dict:
	from huf.ai.decision.evaluation.datasets import questions_for_policy

	return {
		"name": doc.name,
		"title": doc.title,
		"policy": doc.policy,
		"description": doc.description or "",
		"label_source": doc.label_source or "manual",
		"case_count": len(doc.cases or []),
		"modified": str(doc.modified),
		"cases": [{key: getattr(case, key, None) for key in _CASE_FIELDS} for case in doc.cases or []],
		"questions": questions_for_policy(doc.policy),
	}


@frappe.whitelist()
def list_eval_sets(policy: str | None = None) -> dict:
	"""Sets with case count and the latest finished run's best accuracy."""
	require_capability("decision.author")
	filters = {"policy": policy} if policy else {}
	sets = frappe.get_list(
		"Decision Eval Set",
		filters=filters,
		fields=["name", "title", "policy", "case_count", "modified"],
		order_by="modified desc",
		limit_page_length=500,
	)
	for item in sets:
		last = frappe.get_list(
			"Decision Eval Run",
			filters={"eval_set": item["name"], "status": "Done"},
			fields=["name", "finished_at", "metrics_json"],
			order_by="finished_at desc",
			limit_page_length=1,
		)
		item["last_run"] = last[0]["name"] if last else None
		item["last_accuracy"] = None
		item["last_n_correct"] = None
		item["last_n_cases"] = None
		if last:
			try:
				by_dep = (json.loads(last[0]["metrics_json"] or "{}") or {}).get("by_deployment") or {}
			except ValueError:
				by_dep = {}
			# The best deployment's headline case accuracy, with the counts behind it.
			best = max(
				(m for m in by_dep.values() if m.get("accuracy") is not None),
				key=lambda m: m["accuracy"],
				default=None,
			)
			if best:
				item["last_accuracy"] = best["accuracy"]
				item["last_n_correct"] = best.get("n_correct")
				item["last_n_cases"] = best.get("n_cases")
		item["modified"] = str(item["modified"])
	return {"sets": sets}


@frappe.whitelist()
def get_eval_set(name: str) -> dict:
	require_capability("decision.author")
	return _serialize_set(frappe.get_doc("Decision Eval Set", name))


@frappe.whitelist(methods=["POST"])
def save_eval_set(doc: Any) -> dict:
	"""Create (no ``name``) or update a set; the cases in ``doc`` replace the stored ones."""
	require_capability("decision.author")
	data = _json_arg(doc)
	if not isinstance(data, dict):
		frappe.throw(_("doc must be an object."), frappe.ValidationError)
	cases = [_case_row(item) for item in (data.get("cases") or [])]
	if data.get("name"):
		target = frappe.get_doc("Decision Eval Set", data["name"])
	else:
		target = frappe.new_doc("Decision Eval Set")
	for key in ("title", "policy", "description", "label_source"):
		if key in data:
			target.set(key, data[key])
	target.set("cases", [])
	for case in cases:
		target.append("cases", case)
	target.save(ignore_permissions=True)
	return {"name": target.name, "case_count": target.case_count}


@frappe.whitelist(methods=["POST"])
def delete_eval_set(name: str) -> dict:
	require_capability("decision.author")
	frappe.delete_doc("Decision Eval Set", name, ignore_permissions=True)
	return {"name": name}


def nest_dotted_state(rows: list[dict]) -> list[dict]:
	"""Fold ``state.a.b`` columns into one nested ``state`` JSON object per row.

	A policy that binds ``ticket.subject`` reads a nested state, so a ``state.ticket.subject``
	column must become ``{"ticket": {"subject": ...}}``, not the flat key ``"ticket.subject"``.
	Rows that already carry a ``state`` JSON cell, or no ``state.`` columns, pass through.
	A path that is both a value and a parent (``state.a`` and ``state.a.b``) is left flat.
	"""
	out = []
	for row in rows:
		dotted = {
			key[len("state.") :].strip(): value
			for key, value in row.items()
			if key.startswith("state.") and value not in (None, "") and key[len("state.") :].strip()
		}
		has_state = str(row.get("state") or "").strip() != ""
		if has_state or not any("." in key for key in dotted):
			out.append(row)
			continue
		nested: dict[str, Any] = {}
		for path, value in dotted.items():
			node = nested
			*parents, leaf = path.split(".")
			ok = True
			for part in parents:
				child = node.setdefault(part, {})
				if not isinstance(child, dict):
					ok = False
					break
				node = child
			if ok and not isinstance(node.get(leaf), dict):
				node[leaf] = value
			else:
				nested[path] = value
		cleaned = {key: value for key, value in row.items() if not key.startswith("state.")}
		cleaned["state"] = json.dumps(nested, ensure_ascii=False)
		out.append(cleaned)
	return out


@frappe.whitelist(methods=["POST"])
def import_cases(eval_set: str, rows: Any, mode: str = "append") -> dict:
	"""``rows`` is CSV text or a list of row objects. Bad rows are returned, not raised."""
	require_capability("decision.author")
	from huf.ai.decision.evaluation import datasets

	payload = rows
	if isinstance(rows, str) and rows.lstrip().startswith("["):
		payload = _json_arg(rows)
	if isinstance(payload, str | list | tuple):
		payload = nest_dotted_state(datasets._read_rows(payload))
	return datasets.import_cases(eval_set, payload, mode)


@frappe.whitelist()
def cases_from_calls(policy: str, filters: Any = None) -> dict:
	"""Draft cases from recorded calls; nothing is saved until ``save_eval_set``."""
	require_capability("decision.author")
	from huf.ai.decision.evaluation import datasets

	return datasets.cases_from_calls(policy, _json_arg(filters) or {})


@frappe.whitelist(methods=["POST"])
def start_eval_run(eval_set: str, deployments: Any, policy_version: int | None = None) -> dict:
	require_capability("decision.author")
	require_capability("decision.run")
	from huf.ai.decision.evaluation import runner

	return runner.start_eval_run(eval_set, _json_arg(deployments), policy_version)


@frappe.whitelist()
def get_eval_run(name: str) -> dict:
	require_capability("decision.author")
	from huf.ai.decision.evaluation import runner

	return runner.get_eval_run(name)


@frappe.whitelist()
def list_eval_runs(eval_set: str | None = None, policy: str | None = None, limit: int = 50) -> dict:
	require_capability("decision.author")
	filters: dict[str, Any] = {}
	if eval_set:
		filters["eval_set"] = eval_set
	if policy:
		filters["policy"] = policy
	runs = frappe.get_list(
		"Decision Eval Run",
		filters=filters,
		fields=[
			"name",
			"eval_set",
			"policy",
			"policy_version",
			"status",
			"deployments",
			"started_at",
			"finished_at",
			"progress_done",
			"progress_total",
			"creation",
		],
		order_by="creation desc",
		limit_page_length=max(1, min(int(limit), 200)),
	)
	for run in runs:
		try:
			run["deployments"] = json.loads(run["deployments"] or "[]")
		except ValueError:
			run["deployments"] = []
		for key in ("started_at", "finished_at", "creation"):
			run[key] = str(run[key]) if run.get(key) else None
	return {"runs": runs}


@frappe.whitelist()
def compare_eval_runs(names: Any) -> dict:
	require_capability("decision.author")
	from huf.ai.decision.evaluation import compare

	return compare.compare_eval_runs(_json_arg(names))


@frappe.whitelist(methods=["POST"])
def cancel_eval_run(name: str) -> dict:
	require_capability("decision.author")
	from huf.ai.decision.evaluation import runner

	return runner.cancel_eval_run(name)


@frappe.whitelist()
def get_eval_trend(eval_set: str) -> dict:
	require_capability("decision.author")
	from huf.ai.decision.analytics import eval_trend

	return {"points": eval_trend(eval_set)}
