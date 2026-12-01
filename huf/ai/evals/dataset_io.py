# ruff: noqa: TRY003
"""Import / export and schema validation for Evaluation Cases.

Pure helpers (``validate_case_dict``, ``normalize_case``, ``parse_rows``,
``serialize_rows``) have no Frappe dependency beyond ``import frappe`` and are
unit-tested without a bench. ``import_cases`` / ``export_cases`` touch the DB.
"""

import csv
import io
import json
import math
import re

import frappe
from frappe import _

SCHEMA_VERSION = 1
MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
BATCH_SIZE = 500
FORMATS = ("csv", "json")
MODES = ("upsert", "append")
ORIGINS = ("Manual", "Import", "Conversation", "Feedback")
CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")

JSON_FIELDS = (
	"input_context_json",
	"expected_tool_calls_json",
	"forbidden_tool_calls_json",
	"expected_knowledge_json",
	"provenance_json",
)
# Exported / imported columns, in CSV order.
CASE_FIELDS = (
	"case_id",
	"input_prompt",
	"input_context_json",
	"expected_output",
	"expected_tool_calls_json",
	"forbidden_tool_calls_json",
	"expected_knowledge_json",
	"max_latency_ms",
	"max_cost_usd",
	"rubric",
	"tags",
	"enabled",
	"origin",
	"origin_doctype",
	"origin_name",
	"provenance_json",
)
TEXT_FIELDS = ("input_prompt", "expected_output", "rubric", "tags", "origin_doctype", "origin_name")
_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


# ---------------------------------------------------------------- validation


def _loads(value):
	if isinstance(value, str):
		return json.loads(value)
	return value


def _empty(value) -> bool:
	return value is None or (isinstance(value, str) and not value.strip())


def validate_case_dict(row: dict) -> list[str]:
	"""Return a list of human readable problems (empty list means valid)."""
	errors: list[str] = []
	case_id = row.get("case_id")
	if _empty(case_id):
		errors.append("case_id is required")
	elif not CASE_ID_RE.match(str(case_id)):
		errors.append("case_id must be a slug (letters, digits, _ . : -; max 128 chars)")
	if _empty(row.get("input_prompt")):
		errors.append("input_prompt is required")

	parsed: dict = {}
	for field in JSON_FIELDS:
		value = row.get(field)
		if _empty(value):
			continue
		try:
			parsed[field] = _loads(value)
		except (ValueError, TypeError):
			errors.append(f"{field} is not valid JSON")

	ctx = parsed.get("input_context_json")
	if "input_context_json" in parsed:
		if not isinstance(ctx, dict):
			errors.append("input_context_json must be an object")
		else:
			if "messages" in ctx and not isinstance(ctx["messages"], list):
				errors.append("input_context_json.messages must be a list")
			if "variables" in ctx and not isinstance(ctx["variables"], dict):
				errors.append("input_context_json.variables must be an object")

	if "expected_tool_calls_json" in parsed:
		calls = parsed["expected_tool_calls_json"]
		if not isinstance(calls, list):
			errors.append("expected_tool_calls_json must be a list")
		else:
			for i, call in enumerate(calls):
				if not isinstance(call, dict) or not isinstance(call.get("tool"), str) or not call["tool"]:
					errors.append(f"expected_tool_calls_json[{i}] needs a string 'tool'")
				elif "args_match" in call and not isinstance(call["args_match"], dict):
					errors.append(f"expected_tool_calls_json[{i}].args_match must be an object")

	if "forbidden_tool_calls_json" in parsed:
		calls = parsed["forbidden_tool_calls_json"]
		if not isinstance(calls, list):
			errors.append("forbidden_tool_calls_json must be a list")
		else:
			for i, call in enumerate(calls):
				ok = (isinstance(call, str) and call) or (
					isinstance(call, dict) and isinstance(call.get("tool"), str) and call["tool"]
				)
				if not ok:
					errors.append(f"forbidden_tool_calls_json[{i}] must be a tool name or {{tool}}")

	if "expected_knowledge_json" in parsed and not isinstance(parsed["expected_knowledge_json"], dict):
		errors.append("expected_knowledge_json must be an object")
	if "provenance_json" in parsed and not isinstance(parsed["provenance_json"], dict):
		errors.append("provenance_json must be an object")

	for field, cast in (("max_latency_ms", int), ("max_cost_usd", float)):
		value = row.get(field)
		if _empty(value):
			continue
		try:
			number = cast(value) if not isinstance(value, bool) else None
		except (ValueError, TypeError):
			number = None
		if number is None or not math.isfinite(number) or number < 0:
			errors.append(f"{field} must be a non-negative number")

	origin = row.get("origin")
	if not _empty(origin) and origin not in ORIGINS:
		errors.append(f"origin must be one of {', '.join(ORIGINS)}")
	return errors


def _truthy(value) -> int:
	if isinstance(value, str):
		return 0 if value.strip().lower() in ("0", "false", "no", "n", "") else 1
	return 1 if value else 0


def normalize_case(row: dict) -> dict:
	"""Canonical form of a *valid* row: only CASE_FIELDS, JSON re-serialised
	deterministically, numbers cast, blanks as ``None``/defaults."""
	out: dict = {}
	for field in CASE_FIELDS:
		value = row.get(field)
		if field in JSON_FIELDS:
			out[field] = (
				None if _empty(value) else json.dumps(_loads(value), sort_keys=True, separators=(",", ":"))
			)
		elif field == "max_latency_ms":
			out[field] = None if _empty(value) else (int(value) or None)  # 0 = no limit
		elif field == "max_cost_usd":
			out[field] = None if _empty(value) else (round(float(value), 6) or None)  # 0 = no limit
		elif field == "enabled":
			out[field] = 1 if value is None else _truthy(value)
		elif field == "origin":
			out[field] = "Import" if _empty(value) else value
		elif field in TEXT_FIELDS:
			out[field] = None if _empty(value) else str(value)
		else:
			out[field] = None if _empty(value) else str(value).strip()
	out["schema_version"] = SCHEMA_VERSION
	return out


# ----------------------------------------------------------- csv escaping


def _needs_escape(text: str) -> bool:
	return text.lstrip("'")[:1] in _DANGEROUS if text.lstrip("'") else False


def escape_cell(value) -> str:
	"""Neutralise spreadsheet formula injection by prefixing a single quote."""
	if value is None:
		return ""
	text = str(value)
	return "'" + text if _needs_escape(text) else text


def unescape_cell(text: str) -> str:
	"""Inverse of escape_cell."""
	if text.startswith("'") and _needs_escape(text):
		return text[1:]
	return text


# ------------------------------------------------------------ parse / dump


def parse_rows(content, fmt: str) -> list[dict]:
	"""Parse CSV text or JSON (list of objects or {"cases": [...]}) into rows."""
	fmt = (fmt or "").lower()
	if fmt not in FORMATS:
		raise ValueError(f"Unsupported format {fmt!r}; use csv or json")
	if isinstance(content, bytes):
		if len(content) > MAX_BYTES:
			raise ValueError("File exceeds 5 MB limit")
		content = content.decode("utf-8-sig")
	elif isinstance(content, str) and len(content.encode("utf-8")) > MAX_BYTES:
		raise ValueError("File exceeds 5 MB limit")

	if fmt == "json":
		data = json.loads(content) if isinstance(content, str) else content
		if isinstance(data, dict):
			data = data.get("cases")
		if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
			raise ValueError("JSON must be a list of case objects (or {'cases': [...]})")
		rows = data
	else:
		if content.startswith("﻿"):
			content = content[1:]
		reader = csv.DictReader(io.StringIO(content, newline=""))
		if not reader.fieldnames:
			raise ValueError("CSV has no header row")
		unknown = [c for c in reader.fieldnames if c not in CASE_FIELDS]
		if unknown:
			raise ValueError(f"Unknown CSV columns: {', '.join(unknown)}")
		rows = []
		for raw in reader:
			rows.append({k: unescape_cell(v) if isinstance(v, str) else v for k, v in raw.items() if k})
	if len(rows) > MAX_ROWS:
		raise ValueError(f"Too many rows ({len(rows)}); the limit is {MAX_ROWS}")
	return rows


def serialize_rows(rows: list[dict], fmt: str) -> str:
	fmt = (fmt or "").lower()
	if fmt == "json":
		out = []
		for r in rows:
			item = dict(r)
			for f in JSON_FIELDS:
				if item.get(f):
					item[f] = json.loads(item[f]) if isinstance(item[f], str) else item[f]
			out.append(item)
		return json.dumps({"schema_version": SCHEMA_VERSION, "cases": out}, indent=1, sort_keys=True)
	if fmt != "csv":
		raise ValueError(f"Unsupported format {fmt!r}; use csv or json")
	buf = io.StringIO(newline="")
	writer = csv.writer(buf, lineterminator="\n")
	writer.writerow(CASE_FIELDS)
	for r in rows:
		writer.writerow([escape_cell(r.get(f)) for f in CASE_FIELDS])
	return buf.getvalue()


# --------------------------------------------------------------- db layer


def _check_dataset_write(dataset: str) -> None:
	if not frappe.db.exists("Evaluation Dataset", dataset):
		frappe.throw(_("Evaluation Dataset {0} not found.").format(dataset), frappe.DoesNotExistError)
	frappe.has_permission("Evaluation Dataset", "write", dataset, throw=True)


def import_cases(dataset: str, file_or_rows, fmt: str = "json", mode: str = "upsert", dry_run: bool = True) -> dict:
	"""Import cases into ``dataset``. Invalid rows are reported and skipped;
	valid rows are written in batches (rolled back per batch on failure).

	Returns {dry_run, total, created, updated, unchanged, errors:[{row, case_id, errors}]}.
	"""
	if mode not in MODES:
		frappe.throw(_("mode must be one of {0}").format(", ".join(MODES)))
	_check_dataset_write(dataset)
	try:
		rows = file_or_rows if isinstance(file_or_rows, list) else parse_rows(file_or_rows, fmt)
	except ValueError as e:
		frappe.throw(str(e))
	if len(rows) > MAX_ROWS:
		frappe.throw(_("Too many rows ({0}); the limit is {1}").format(len(rows), MAX_ROWS))

	existing = {
		r.case_id: r
		for r in frappe.get_all(
			"Evaluation Case",
			filters={"dataset": dataset},
			fields=["name", "case_id", *[f for f in CASE_FIELDS if f != "case_id"]],
			limit_page_length=0,
		)
	}
	report = {"dry_run": bool(dry_run), "total": len(rows), "created": 0, "updated": 0, "unchanged": 0, "errors": []}
	seen: set[str] = set()
	work: list[tuple[str, dict, str | None]] = []  # (action, normalized, existing name)

	for idx, row in enumerate(rows, start=1):
		errs = validate_case_dict(row)
		case_id = None if _empty(row.get("case_id")) else str(row["case_id"]).strip()
		if not errs and case_id in seen:
			errs.append("duplicate case_id in file")
		if errs:
			report["errors"].append({"row": idx, "case_id": case_id, "errors": errs})
			continue
		seen.add(case_id)
		norm = normalize_case({**row, "case_id": case_id})
		current = existing.get(case_id)
		if current is None:
			work.append(("create", norm, None))
		elif mode == "append":
			report["errors"].append({"row": idx, "case_id": case_id, "errors": ["case_id already exists (append mode)"]})
		elif _same(norm, current):
			report["unchanged"] += 1
		else:
			work.append(("update", norm, current.name))

	report["created"] = sum(1 for a, _n, _x in work if a == "create")
	report["updated"] = sum(1 for a, _n, _x in work if a == "update")
	if dry_run or not work:
		return report

	from huf.huf.doctype.evaluation_dataset.evaluation_dataset import refresh_case_count

	for start in range(0, len(work), BATCH_SIZE):
		savepoint = f"eval_import_{start}"
		frappe.db.savepoint(savepoint)
		try:
			for action, norm, name in work[start : start + BATCH_SIZE]:
				doc = frappe.get_doc("Evaluation Case", name) if action == "update" else frappe.new_doc("Evaluation Case")
				doc.update({**norm, "dataset": dataset})
				doc.flags.skip_case_count = True
				doc.save() if action == "update" else doc.insert()
		except Exception:
			frappe.db.rollback(save_point=savepoint)
			raise
	refresh_case_count(dataset)
	return report


def _same(norm: dict, current) -> bool:
	"""True when the stored case already equals the normalised import row."""
	stored = normalize_case(dict(current))
	return all(norm.get(f) == stored.get(f) for f in (*CASE_FIELDS, "schema_version"))


def export_cases(dataset: str, fmt: str = "json") -> str:
	frappe.has_permission("Evaluation Dataset", "read", dataset, throw=True)
	rows = frappe.get_all(
		"Evaluation Case",
		filters={"dataset": dataset},
		fields=list(CASE_FIELDS),
		order_by="case_id asc",
		limit_page_length=MAX_ROWS + 1,
	)
	if len(rows) > MAX_ROWS:
		frappe.throw(_("Dataset exceeds the {0} case export limit.").format(MAX_ROWS))
	return serialize_rows(rows, fmt)
