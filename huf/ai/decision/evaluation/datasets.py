"""Eval set data handling: case parsing (pure), CSV import, cases from recorded calls.

``parse_case_rows`` and ``set_fingerprint`` touch no database. The functions that read or write
Decision Eval Set / Decision Call rows go through ``frappe.get_doc`` / ``frappe.get_list`` so
document permissions and the Decision Call row-level rules apply.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Iterable
from typing import Any

import frappe
from frappe import _

from huf.ai.decision.evaluation.common import _parse_answers
from huf.ai.decision.evaluation.metrics import coerce_bool

MAX_IMPORT_ROWS = 5000
MAX_IMPORT_BYTES = 1_000_000
MAX_CALL_ROWS = 1000

CSV_COLUMNS = ("state", "candidates", "expected", "tags", "weight")


class DatasetError(ValueError):
	"""Raised for input that cannot be read at all (too large, not CSV, not a list)."""


# -- Pure parsing ----------------------------------------------------------------------------


def _read_rows(rows: Any) -> list[dict]:
	if isinstance(rows, str):
		if len(rows.encode("utf-8")) > MAX_IMPORT_BYTES:
			raise DatasetError(f"Import text is larger than {MAX_IMPORT_BYTES} bytes")
		text = rows.lstrip("﻿")
		reader = csv.DictReader(io.StringIO(text, newline=""))
		return [{(key or "").strip(): value for key, value in row.items()} for row in reader]
	if isinstance(rows, list | tuple):
		if not all(isinstance(row, dict) for row in rows):
			raise DatasetError("rows must be a list of objects")
		return [dict(row) for row in rows]
	raise DatasetError("rows must be CSV text or a list of objects")


def _blank(value: Any) -> bool:
	return value is None or (isinstance(value, str) and not value.strip())


def _json_cell(value: Any, row: int, column: str, errors: list[dict]) -> Any:
	if isinstance(value, dict | list):
		return value
	try:
		return json.loads(value)
	except (TypeError, ValueError):
		errors.append({"row": row, "column": column, "message": _("Not valid JSON")})
		return None


def _dotted(row: dict, prefix: str) -> dict[str, Any]:
	head = prefix + "."
	return {
		key[len(head) :].strip(): value
		for key, value in row.items()
		if key.startswith(head) and not _blank(value) and key[len(head) :].strip()
	}


def _normalise_expected(kind: str | None, value: Any) -> tuple[Any, str | None]:
	"""Coerce an expected label for its question kind; returns ``(value, error)``."""
	if kind == "judge":
		flag = coerce_bool(value)
		if flag is None:
			return None, "Expected a yes/no value"
		return flag, None
	if kind == "score":
		if isinstance(value, bool):
			return None, "Expected a number or candidate id"
		if isinstance(value, int | float):
			return float(value), None
		text = str(value).strip()
		try:
			return float(text), None
		except ValueError:
			return text, None
	if isinstance(value, dict | list):
		return None, "Expected a single label"
	return str(value).strip(), None


def _parse_candidates(raw: Any, row: int, errors: list[dict]) -> list[dict]:
	if _blank(raw):
		return []
	items: Any
	if isinstance(raw, list):
		items = raw
	elif isinstance(raw, str) and raw.strip().startswith("["):
		items = _json_cell(raw, row, "candidates", errors)
		if items is None:
			return []
	else:
		items = [part.strip() for part in str(raw).split("|") if part.strip()]
	out: list[dict] = []
	for item in items:
		if isinstance(item, dict) and item.get("id") not in (None, ""):
			out.append({"id": str(item["id"]), "description": str(item.get("description", ""))})
		elif isinstance(item, str | int | float) and not isinstance(item, bool) and str(item).strip():
			out.append({"id": str(item).strip(), "description": ""})
		else:
			errors.append({"row": row, "column": "candidates", "message": _("Each candidate needs an id")})
			return []
	return out


def parse_case_rows(
	rows: Any, questions: dict[str, str], options: dict[str, set[str]] | None = None
) -> tuple[list[dict], list[dict]]:
	"""Turn CSV text or a list of dicts into eval cases.

	Columns: ``state`` (JSON object) or ``state.<key>`` columns; ``expected`` (JSON object) or
	``expected.<question_id>`` columns; ``candidates`` (JSON list or ``a|b|c``); ``tags``;
	``weight``. Returns ``(cases, errors)`` where each case is
	``{state_json, candidates_json, expected_json, tags, weight}`` and each error is
	``{row, column, message}`` (``row`` is the 1-based data row). Rows with errors are dropped.
	``questions`` maps question id to kind; unknown expected keys are errors when it is non-empty.
	``options`` maps a select question id to its allowed option ids; a label outside them is an
	error unless the row carries its own ``candidates``.
	"""
	data = _read_rows(rows)
	if len(data) > MAX_IMPORT_ROWS:
		raise DatasetError(f"At most {MAX_IMPORT_ROWS} rows can be imported at once")

	cases: list[dict] = []
	errors: list[dict] = []
	for index, row in enumerate(data, start=1):
		if all(_blank(value) for value in row.values()):
			continue
		row_errors: list[dict] = []

		state: Any = None
		if not _blank(row.get("state")):
			state = _json_cell(row["state"], index, "state", row_errors)
			if state is not None and not isinstance(state, dict):
				row_errors.append(
					{"row": index, "column": "state", "message": _("State must be a JSON object")}
				)
		else:
			state = _dotted(row, "state")
			if not state:
				row_errors.append({"row": index, "column": "state", "message": _("State is required")})

		expected: Any = None
		if not _blank(row.get("expected")):
			expected = _json_cell(row["expected"], index, "expected", row_errors)
			if expected is not None and not isinstance(expected, dict):
				row_errors.append(
					{"row": index, "column": "expected", "message": _("Expected must be a JSON object")}
				)
				expected = None
		else:
			expected = _dotted(row, "expected")
		if isinstance(expected, dict):
			if not expected:
				row_errors.append(
					{"row": index, "column": "expected", "message": _("Expected labels are required")}
				)
			clean: dict[str, Any] = {}
			for key, value in expected.items():
				if questions and key not in questions:
					row_errors.append(
						{"row": index, "column": f"expected.{key}", "message": _("Unknown question")}
					)
					continue
				coerced, problem = _normalise_expected(questions.get(key), value)
				if problem:
					row_errors.append({"row": index, "column": f"expected.{key}", "message": _(problem)})
				else:
					clean[key] = coerced
			expected = clean

		candidates = _parse_candidates(row.get("candidates"), index, row_errors)
		if options and not candidates and isinstance(expected, dict):
			for key, value in expected.items():
				allowed = options.get(key)
				if allowed and str(value) not in allowed:
					row_errors.append(
						{
							"row": index,
							"column": f"expected.{key}",
							"message": _("Not an option of this question"),
						}
					)

		weight = 1.0
		if not _blank(row.get("weight")):
			try:
				weight = float(row["weight"])
				if weight < 0:
					raise ValueError
			except (TypeError, ValueError):
				row_errors.append(
					{"row": index, "column": "weight", "message": _("Weight must be a non-negative number")}
				)

		if row_errors:
			errors.extend(row_errors)
			continue
		cases.append(
			{
				"state_json": json.dumps(state, ensure_ascii=False, sort_keys=True),
				"candidates_json": json.dumps(candidates, ensure_ascii=False) if candidates else "",
				"expected_json": json.dumps(expected, ensure_ascii=False, sort_keys=True),
				"tags": str(row.get("tags") or "").strip(),
				"weight": weight,
			}
		)
	return cases, errors


def set_fingerprint(cases: Iterable[Any]) -> str:
	"""Stable SHA-256 over the labelled content of cases (dicts or child rows). Independent of
	key order and whitespace, so a compare can tell whether two runs saw the same set."""
	canonical = []
	for case in cases:
		get = (
			case.get
			if isinstance(case, dict)
			else (lambda key, default=None, _c=case: getattr(_c, key, default))
		)
		item = {}
		for key in ("state_json", "candidates_json", "expected_json"):
			raw = get(key) or ""
			try:
				item[key] = json.loads(raw) if raw else None
			except (TypeError, ValueError):
				item[key] = raw
		item["weight"] = float(get("weight") if get("weight") is not None else 1.0)
		canonical.append(item)
	encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
	return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def case_problems(case: Any, questions: dict[str, str]) -> list[str]:
	"""Validation messages for one stored case row (used by the Eval Set controller)."""
	problems: list[str] = []
	state = _loads(getattr(case, "state_json", None))
	if not isinstance(state, dict):
		problems.append("state_json must be a JSON object")
	raw_candidates = getattr(case, "candidates_json", None)
	if raw_candidates and not isinstance(_loads(raw_candidates), list):
		problems.append("candidates_json must be a JSON list")
	expected = _loads(getattr(case, "expected_json", None))
	if not isinstance(expected, dict) or not expected:
		problems.append("expected_json must be a non-empty JSON object")
	elif questions:
		unknown = sorted(key for key in expected if key not in questions)
		if unknown:
			problems.append("expected_json has unknown questions: " + ", ".join(unknown))
	return problems


def expand_dotted_state(state: Any) -> Any:
	"""Nest legacy flat dotted keys: ``{"ticket.subject": "x"}`` becomes ``{"ticket": {"subject": "x"}}``.

	Early imports stored the CSV column names (``state.ticket.subject``) as literal flat keys, which the
	policy's state bindings cannot read. A key without a dot, and a state that already holds the nested
	form, are left as they are; an explicitly nested value wins over a dotted key for the same path."""
	if not isinstance(state, dict) or not any(isinstance(k, str) and "." in k for k in state):
		return state
	out: dict[str, Any] = {}
	dotted: list[tuple[str, Any]] = []
	for key, value in state.items():
		if isinstance(key, str) and "." in key:
			dotted.append((key, value))
		else:
			out[key] = value
	for key, value in dotted:
		parts = [part for part in key.split(".") if part]
		if not parts:
			continue
		node = out
		for part in parts[:-1]:
			child = node.get(part)
			if not isinstance(child, dict):
				if part in node:
					break
				child = node[part] = {}
			node = child
		else:
			node.setdefault(parts[-1], value)
	return out


def _loads(raw: Any) -> Any:
	if isinstance(raw, dict | list):
		return raw
	try:
		return json.loads(raw) if raw else None
	except (TypeError, ValueError):
		return None


# -- Database-backed helpers -----------------------------------------------------------------


def questions_for_policy(policy: str, policy_version: str | None = None) -> dict[str, str]:
	"""``{question_id: kind}`` for a policy's given version, else current published version,
	else the master definition. Empty when nothing is readable."""
	definition_raw = None
	version = policy_version
	if not version:
		version = frappe.db.get_value("Decision Policy", policy, "current_version")
	if version:
		definition_raw = frappe.db.get_value("Decision Policy Version", version, "definition_json")
	if not definition_raw:
		definition_raw = frappe.db.get_value("Decision Policy", policy, "definition_json")
	definition = _loads(definition_raw)
	if not isinstance(definition, dict):
		return {}
	out: dict[str, str] = {}
	for question in definition.get("questions") or []:
		if isinstance(question, dict) and question.get("id"):
			out[str(question["id"])] = str(question.get("kind") or "select")
	return out


def options_for_policy(policy: str, policy_version: str | None = None) -> dict[str, set[str]]:
	"""``{question_id: {option ids}}`` for select questions that declare options."""
	definition_raw = None
	version = policy_version or frappe.db.get_value("Decision Policy", policy, "current_version")
	if version:
		definition_raw = frappe.db.get_value("Decision Policy Version", version, "definition_json")
	if not definition_raw:
		definition_raw = frappe.db.get_value("Decision Policy", policy, "definition_json")
	definition = _loads(definition_raw)
	out: dict[str, set[str]] = {}
	if not isinstance(definition, dict):
		return out
	for question in definition.get("questions") or []:
		if not isinstance(question, dict) or not question.get("id"):
			continue
		if str(question.get("kind") or "select") != "select":
			continue
		ids = {
			str(option["id"])
			for option in question.get("options") or []
			if isinstance(option, dict) and option.get("id") not in (None, "")
		}
		if ids:
			out[str(question["id"])] = ids
	return out


def import_cases(eval_set: str, rows: Any, mode: str = "append") -> dict:
	"""Parse ``rows`` and add the valid ones to the set. Bad rows come back in ``errors``."""
	if mode not in ("append", "replace"):
		frappe.throw(_("mode must be append or replace"), frappe.ValidationError)
	doc = frappe.get_doc("Decision Eval Set", eval_set)
	doc.check_permission("write")
	try:
		cases, errors = parse_case_rows(
			rows, questions_for_policy(doc.policy), options_for_policy(doc.policy)
		)
	except DatasetError as exc:
		frappe.throw(str(exc), frappe.ValidationError)
	if errors and not cases and mode == "replace":
		# Do not wipe a set because the replacement file was entirely invalid.
		return {"imported": 0, "errors": errors, "case_count": len(doc.cases or [])}
	if mode == "replace":
		doc.set("cases", [])
	for case in cases:
		doc.append("cases", case)
	doc.save()
	return {"imported": len(cases), "errors": errors, "case_count": len(doc.cases or [])}


def _expected_from_answers(answers: dict[str, dict], questions: dict[str, str]) -> dict[str, Any]:
	expected: dict[str, Any] = {}
	for question_id, answer in answers.items():
		if not isinstance(answer, dict) or answer.get("value") in (None, ""):
			continue
		if questions and question_id not in questions:
			continue
		kind = questions.get(question_id, "select")
		value = answer["value"]
		if kind == "judge":
			try:
				expected[question_id] = float(value) >= 0.5
			except (TypeError, ValueError):
				flag = coerce_bool(value)
				if flag is not None:
					expected[question_id] = flag
		elif kind == "score":
			try:
				expected[question_id] = float(value)
			except (TypeError, ValueError):
				expected[question_id] = str(value)
		else:
			expected[question_id] = str(value)
	return expected


def cases_from_calls(policy: str, filters: dict | None = None) -> dict:
	"""Draft labelled cases from recorded Decision Calls (nothing is saved).

	The label is the answer the call returned: Decision Call has no separate correction field,
	so review the draft before keeping it. Calls without a stored state snapshot (the policy ran
	with ``store_state`` off) cannot be replayed and are counted in ``skipped``.
	"""
	filters = filters or {}
	questions = questions_for_policy(policy)
	query: dict[str, Any] = {"policy": policy, "status": "success"}
	for key in ("surface", "resolved_deployment", "origin_type", "policy_version"):
		if filters.get(key):
			query[key] = filters[key]
	if filters.get("from_date") and filters.get("to_date"):
		query["started_at"] = ["between", [filters["from_date"], filters["to_date"]]]
	elif filters.get("from_date"):
		query["started_at"] = [">=", filters["from_date"]]
	elif filters.get("to_date"):
		query["started_at"] = ["<=", filters["to_date"]]
	limit = min(int(filters.get("limit") or 200), MAX_CALL_ROWS)

	rows = frappe.get_list(
		"Decision Call",
		filters=query,
		fields=["name", "state_snapshot", "answer_json", "candidate_ids_json"],
		order_by="started_at desc",
		limit_page_length=limit,
	)
	cases: list[dict] = []
	skipped = 0
	for row in rows:
		state = _loads(row.get("state_snapshot"))
		expected = _expected_from_answers(_parse_answers(row.get("answer_json")), questions)
		if not isinstance(state, dict) or not expected:
			skipped += 1
			continue
		candidate_ids = _loads(row.get("candidate_ids_json")) or []
		candidates = [{"id": str(item), "description": ""} for item in candidate_ids if str(item)]
		cases.append(
			{
				"state_json": json.dumps(state, ensure_ascii=False, sort_keys=True),
				"candidates_json": json.dumps(candidates, ensure_ascii=False) if candidates else "",
				"expected_json": json.dumps(expected, ensure_ascii=False, sort_keys=True),
				"tags": "from_call",
				"weight": 1.0,
				"label_source_ref": row["name"],
			}
		)
	return {"cases": cases, "skipped": skipped, "scanned": len(rows)}
