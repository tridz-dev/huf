"""Unified draft validation report for the Hub flow builder (T06-PR3).

``validate_flow_draft`` merges the separate checks a flow author otherwise has to run one by one into a single
model-fixable report. This module is the pure assembler: callers (``huf.ai.tools.hub.flow_builder``) collect the
findings from the existing validators, publish guard, preflight and permission checks, and ``assemble`` shapes them
into one dict. It only reads its inputs; it does not touch the database and never invents a new rule.

Report shape::

    {ok, mode, errors[], issues[], warnings[], sensitive[], permission_gaps[], preflight[], suggested_fixes[]}

Every item in those lists is ``{node_id, field, code, message, fix}``. ``fix`` is a flat PR2 patch operation
``{"op": ..., <flat keys>}`` (the shape ``patch.apply_ops`` accepts) or ``None`` when no safe automatic
operation exists, for example a permission the author must grant elsewhere.

Rules:

* ``errors`` are structural problems and always block.
* ``issues`` are unfinished things. They block in ``publish`` mode and are only warnings in ``draft`` mode.
* ``permission_gaps`` always block in ``publish`` mode. They are reported in ``draft`` mode too, as warnings.
* ``preflight`` findings with severity ``error`` block in ``publish`` mode.
* ``sensitive`` lists nodes that need the publish capability. It is information, not a failure.
* Duplicates are dropped by ``(node_id, field, code)``, so one problem is named once.
"""

from __future__ import annotations

MODE_DRAFT = "draft"
MODE_PUBLISH = "publish"
MODES = (MODE_DRAFT, MODE_PUBLISH)

SEVERITY_ERROR = "error"

# Plain-language copy for preflight finding codes. The validator's own codes are described by ``error_copy``.
PREFLIGHT_MESSAGES = {
	"TEMPLATE_MISSING": "The message template this step sends does not exist.",
	"TEMPLATE_UNCHECKED": "The message template could not be checked.",
	"SEND_GATEWAY_UNSUPPORTED": "The gateway this step sends through does not support this kind of message.",
	"SEND_GUARD_CONFIG_MISSING": "The send safety settings are missing.",
	"SEND_RECIPIENT_LITERAL": "The recipient is typed in directly. Pick it from data instead.",
	"SEND_RETRY_FORBIDDEN": "This step may not be retried automatically.",
	"CONDITION_FACT_UNKNOWN": "The condition checks a fact that does not exist.",
	"CONDITION_FALLBACK_MISSING": "The condition has no fallback path.",
	"APP_GATEWAY_NOT_ALLOWED": "This flow may not use that gateway.",
	"APP_GATEWAY_NOT_FIXED": "The app gateway is not set for this step.",
	"APP_HANDOFF_TARGET": "The handoff target is not allowed for this app.",
	"AUDIENCE_ESTIMATE_UNAVAILABLE": "The audience size could not be estimated.",
	"PREFLIGHT_CHECK_ERROR": "A preflight check failed to run.",
	"PREFLIGHT_HOOK_ERROR": "An app preflight check failed to run.",
	"PREFLIGHT_HOOK_BAD_RESULT": "An app preflight check returned an unexpected result.",
}
GENERIC_PREFLIGHT_MESSAGE = "This step did not pass a preflight check."

PERMISSION_MESSAGES = {
	"PERMISSION_DENIED": "You do not have {ptype} access to {doctype}, so this step cannot use it.",
	"RUN_IDENTITY_DENIED": "The flow owner does not have {ptype} access to {doctype}, so runs would fail.",
	"DOCTYPE_NOT_ACCESSIBLE": "The document type {doctype} is not accessible to you.",
	"AGENT_NOT_ACCESSIBLE": "The agent is not accessible. Pick an agent you can use.",
	"AGENT_DISABLED": "The agent is disabled. Pick an enabled agent.",
	"TOOL_NOT_FOUND": "The tool does not exist or cannot be used in a flow.",
}

_UNREACHABLE = "UNREACHABLE_NODE"
_CYCLE = "CYCLE"
_CLEARABLE_CODES = ("DANGLING_REFERENCE", "AGENT_NOT_ACCESSIBLE", "AGENT_DISABLED")


def item(node_id, field, code, message, fix=None) -> dict:
	"""One report row. ``fix`` is a patch operation dict or ``None``."""
	return {"node_id": node_id, "field": field, "code": code, "message": message, "fix": fix}


def fix_for(code: str, node_id: str | None, field: str | None) -> dict | None:
	"""The PR2 patch operation that clears ``code``, or ``None`` when no safe automatic operation exists."""
	if not node_id:
		return None
	if code == _UNREACHABLE:
		return {"op": "remove_node", "node_id": node_id}
	if code == _CYCLE:
		return {"op": "disconnect", "from": node_id}
	if code in _CLEARABLE_CODES and field and field.startswith("config.") and field.count(".") == 1:
		key = field.split(".", 1)[1]
		return {"op": "update_node_config", "node_id": node_id, "config": {key: None}}
	return None


def _dedupe(rows: list[dict]) -> list[dict]:
	seen: set[tuple] = set()
	out: list[dict] = []
	for row in rows:
		key = (row["node_id"], row["field"], row["code"])
		if key in seen:
			continue
		seen.add(key)
		out.append(row)
	return out


def _preflight_rows(findings: list[dict]) -> list[dict]:
	rows = []
	for finding in findings:
		code = finding.get("code") or ""
		node_id = finding.get("node_id")
		message = PREFLIGHT_MESSAGES.get(code, GENERIC_PREFLIGHT_MESSAGE)
		rows.append(
			{
				"node_id": node_id,
				"field": None,
				"code": code,
				"message": message,
				"fix": None,
				"severity": finding.get("severity") or SEVERITY_ERROR,
			}
		)
	seen: set[tuple] = set()
	unique = []
	for row in rows:
		key = (row["node_id"], row["code"])
		if key not in seen:
			seen.add(key)
			unique.append(row)
	return unique


def _strip_severity(rows: list[dict]) -> list[dict]:
	return [{k: v for k, v in row.items() if k != "severity"} for row in rows]


def assemble(
	*,
	mode: str,
	errors: list[dict] | None = None,
	issues: list[dict] | None = None,
	sensitive: list[dict] | None = None,
	preflight: list[dict] | None = None,
	permission_gaps: list[dict] | None = None,
) -> dict:
	"""Merge the collected findings into one report.

	``errors``, ``issues`` and ``permission_gaps`` are rows built with :func:`item`. ``preflight`` rows are raw
	``{node_id, code, severity}`` findings. ``sensitive`` rows are ``{id, label, ...}`` from the publish guard.
	"""
	if mode not in MODES:
		raise ValueError(f"mode must be one of {MODES}, got {mode!r}")  # noqa: TRY003

	error_rows = _dedupe([_with_fix(r) for r in errors or []])
	issue_rows = _dedupe([_with_fix(r) for r in issues or []])
	gap_rows = _dedupe([_with_fix(r) for r in permission_gaps or []])
	covered = {(r["node_id"], r["code"]) for r in (*error_rows, *issue_rows, *gap_rows)}
	pre_rows = [r for r in _preflight_rows(preflight or []) if (r["node_id"], r["code"]) not in covered]
	blocking_preflight = [r for r in pre_rows if r["severity"] == SEVERITY_ERROR]

	if mode == MODE_PUBLISH:
		blocking_issues, warnings = issue_rows, []
		blocking_gaps = gap_rows
	else:
		blocking_issues, warnings = [], list(issue_rows) + list(gap_rows)
		blocking_gaps = []

	ok = not error_rows and not blocking_issues and not blocking_gaps and not blocking_preflight
	if mode == MODE_DRAFT:
		ok = not error_rows

	fixes = [
		{"node_id": r["node_id"], "code": r["code"], "fix": r["fix"]}
		for r in (*error_rows, *blocking_issues, *blocking_gaps, *warnings)
		if r.get("fix")
	]
	return {
		"ok": ok,
		"mode": mode,
		"errors": error_rows,
		"issues": blocking_issues,
		"warnings": warnings if mode == MODE_DRAFT else [],
		"sensitive": list(sensitive or []),
		"permission_gaps": blocking_gaps if mode == MODE_PUBLISH else [],
		"preflight": _strip_severity(pre_rows),
		"suggested_fixes": fixes,
	}


def _with_fix(row: dict) -> dict:
	"""Copy ``row`` with a fix attached when the caller did not already supply one."""
	fix = row.get("fix")
	if fix is None:
		fix = fix_for(row.get("code", ""), row.get("node_id"), row.get("field"))
	return {
		"node_id": row.get("node_id"),
		"field": row.get("field"),
		"code": row.get("code", ""),
		"message": row.get("message", ""),
		"fix": fix,
	}


def permission_message(code: str, **values) -> str:
	"""Plain sentence for a permission gap code. Unknown codes fall back to a generic sentence."""
	template = PERMISSION_MESSAGES.get(code, "This step cannot be used with your permissions.")
	return template.format(**{k: v for k, v in values.items() if v is not None}) if "{" in template else template
