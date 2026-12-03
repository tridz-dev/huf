"""Trace-based diagnosis of a failed flow run (T06-PR8).

Pure functions: no database access. The Hub tools in ``huf.ai.tools.hub.flow_builder`` read the run, its tool-call
rows and the flow graph, mask personal data, and hand plain dicts to :func:`diagnose`. The result names the failed
step, a plain-language cause code and explanation, the evidence rows it was based on, and at most a few PR2 patch
operations. The caller validates those operations before offering them.

Result shape::

    {status, failed_node, cause_code, explanation, evidence[], suggested_patch: {ops[]}, confidence}

Causes are matched deterministically on the stored error text and the structured tool-call status, in a fixed
order. An unmatched failure is reported as ``UNKNOWN`` with no fix, never guessed at. Only a missing-variable
failure gets an automatic fix, and only when exactly one config value of the failed step refers to that variable.
"""

from __future__ import annotations

import re

FAILED_STATUSES = frozenset({"Failed", "Cancelled"})
WAITING_STATUSES = frozenset(
	{"Queued", "Running", "Waiting Approval", "Waiting User", "Waiting Code", "Waiting Timer"}
)
TOOL_FAILED = "Failed"
TEXT_LIMIT = 300

APPROVAL_TIMEOUT = "APPROVAL_TIMEOUT"
TOOL_PERMISSION_DENIED = "TOOL_PERMISSION_DENIED"
PROVIDER_ERROR = "PROVIDER_ERROR"
CONDITION_TYPE_MISMATCH = "CONDITION_TYPE_MISMATCH"
MISSING_VARIABLE = "MISSING_VARIABLE"
UNKNOWN = "UNKNOWN"
NO_FAILURE = "NO_FAILURE"

# Ordered: the first matching rule wins. Approval timeouts go first because their text also says "in time".
_RULES: tuple[tuple[str, re.Pattern], ...] = (
	(
		APPROVAL_TIMEOUT,
		re.compile(r"no one answered|approval.*time(d)? ?out|in time, so the run was stopped", re.I),
	),
	(
		TOOL_PERMISSION_DENIED,
		re.compile(
			r"do not have permission|don'?t have permission|not permitted|permission denied|no permission|"
			r"not allowed to (create|change|update|delete|read|write|send|use)",
			re.I,
		),
	),
	(
		PROVIDER_ERROR,
		re.compile(
			r"provider|rate.?limit|\b429\b|quota|api.?key|timed? ?out|service unavailable|(?:http|status|error|code)\W{0,3}5\d\d\b|connection (refused|reset)",
			re.I,
		),
	),
	(
		CONDITION_TYPE_MISMATCH,
		re.compile(
			r"type mismatch|can.?t compare|cannot compare|not comparable|unsupported operand|"
			r"expected (a |an )?(number|date|text|list|boolean)|is not (a |an )?(number|date|list|text|boolean)",
			re.I,
		),
	),
	(
		MISSING_VARIABLE,
		re.compile(
			r"undefined variable|unknown variable|missing variable|no value for|does not exist in context|"
			r"references? an? (undefined|missing)",
			re.I,
		),
	),
)

_QUOTED = re.compile(r"['\"]([A-Za-z_][\w.]*)['\"]")

_EXPLANATIONS = {
	APPROVAL_TIMEOUT: "Nobody answered the approval step in time, so the run stopped there.",
	TOOL_PERMISSION_DENIED: "The step tried to use a record or tool the flow's user is not allowed to use.",
	PROVIDER_ERROR: "The service the step calls (an AI provider or an external system) failed or is not set up.",
	CONDITION_TYPE_MISMATCH: "The step compared values of different kinds, so the check could not be decided.",
	MISSING_VARIABLE: "The step refers to a value that the flow does not have at that point.",
	UNKNOWN: "The run failed, but the stored error does not match a known cause.",
	NO_FAILURE: "Nothing failed in this run.",
}

_NO_FIX = {
	APPROVAL_TIMEOUT: "No automatic fix. Connect a path for time-outs or ask the approvers to answer sooner.",
	TOOL_PERMISSION_DENIED: "No automatic fix. Ask an admin to grant the access or pick a step the user can use.",
	PROVIDER_ERROR: "No automatic fix. Check the provider or integration settings and run again.",
	CONDITION_TYPE_MISMATCH: "No automatic fix. Change the compared value so both sides have the same kind.",
	UNKNOWN: "No automatic fix. Read the evidence and check the step's settings.",
	NO_FAILURE: "",
}


def classify(message: str | None, *, structured: bool = False) -> tuple[str, str]:
	"""``(cause_code, confidence)`` for an error text. ``structured`` marks a failed tool call, which is more reliable."""
	text = (message or "").strip()
	if not text:
		return UNKNOWN, "low"
	for code, pattern in _RULES:
		if pattern.search(text):
			return code, "high" if structured else "medium"
	return UNKNOWN, "low"


def _truncate(text, limit: int = TEXT_LIMIT) -> str:
	text = "" if text is None else str(text)
	return text if len(text) <= limit else text[: limit - 1] + "…"


def _nodes_by_id(graph: dict) -> dict:
	nodes = graph.get("nodes") if isinstance(graph, dict) else None
	if isinstance(nodes, dict):
		nodes = list(nodes.values())
	return {n["id"]: n for n in (nodes or []) if isinstance(n, dict) and n.get("id")}


def _step_name(node: dict | None, node_id: str | None) -> str:
	from huf.ai.graph.error_copy import step_title

	return step_title(node, node_id)


def first_failed_call(tool_calls: list[dict]) -> dict | None:
	"""The earliest failed tool call (rows are ordered by start time by the caller), or ``None``."""
	for call in tool_calls:
		if call.get("status") == TOOL_FAILED:
			return call
	return None


def missing_variable_fix(node: dict | None, node_id: str | None, message: str | None) -> dict | None:
	"""The one exact fix for a missing variable: clear the single config value that refers to it. ``None`` otherwise."""
	if not node_id or not isinstance(node, dict):
		return None
	match = _QUOTED.search(message or "")
	if not match:
		return None
	name = match.group(1)
	config = node.get("config") if isinstance(node.get("config"), dict) else {}
	word = re.compile(rf"(?<![\w.]){re.escape(name)}(?![\w])")
	keys = [k for k, v in config.items() if isinstance(v, str) and word.search(v)]
	if len(keys) != 1:
		return None
	return {"op": "update_node_config", "node_id": node_id, "config": {keys[0]: None}}


def diagnose(run: dict, tool_calls: list[dict], graph: dict | None) -> dict:
	"""Explain why ``run`` stopped. ``run`` holds name, status, last_error, current_node_id; inputs are already masked."""
	graph = graph if isinstance(graph, dict) else {}
	nodes = _nodes_by_id(graph)
	status = run.get("status")
	failed = first_failed_call(tool_calls)
	if status not in FAILED_STATUSES and not failed:
		return _result(
			status=status or "",
			failed_node=None,
			cause=NO_FAILURE,
			message="" if status in WAITING_STATUSES or status == "Success" else run.get("last_error"),
			confidence="high",
			node=None,
			evidence=[],
		)

	if failed:
		node_id = failed.get("flow_node_id") or None
		message = failed.get("error_message") or run.get("last_error")
		cause, confidence = classify(message, structured=True)
		evidence = [_evidence("tool_call", node_id, failed.get("tool"), message)]
	else:
		node_id = run.get("current_node_id") or None
		message = run.get("last_error")
		cause, confidence = classify(message)
		evidence = []
	if run.get("last_error") and not failed:
		evidence.append(_evidence("run.last_error", node_id, None, run.get("last_error")))
	node = nodes.get(node_id)
	fix = missing_variable_fix(node, node_id, message) if cause == MISSING_VARIABLE else None
	return _result(
		status=status or "",
		failed_node=node_id,
		cause=cause,
		message=message,
		confidence=confidence,
		node=node,
		evidence=evidence,
		ops=[fix] if fix else [],
	)


def _evidence(source: str, node_id: str | None, tool: str | None, text) -> dict:
	row = {"source": source, "node_id": node_id, "text": _truncate(text)}
	if tool:
		row["tool"] = tool
	return row


def _result(*, status, failed_node, cause, message, confidence, node, evidence, ops=()) -> dict:
	if cause == NO_FAILURE:
		explanation = _EXPLANATIONS[NO_FAILURE]
		if status in WAITING_STATUSES:
			explanation = f"The run is {status.lower()}; nothing has failed yet."
		elif status == "Success":
			explanation = "The run finished successfully."
		return {
			"status": status,
			"failed_node": None,
			"cause_code": None,
			"explanation": explanation,
			"evidence": [],
			"suggested_patch": {"ops": []},
			"confidence": "high",
		}
	name = _step_name(node, failed_node) if failed_node else None
	explanation = _EXPLANATIONS.get(cause, _EXPLANATIONS[UNKNOWN])
	if name:
		explanation = f"{name} failed. {explanation}"
	if message:
		explanation = f"{explanation} Stored error: {_truncate(message, 160)}"
	fix_note = _NO_FIX.get(cause, "")
	if ops:
		fix_note = (
			"Suggested fix: clear the value that refers to the missing variable. Preview it before applying."
		)
	if fix_note:
		explanation = f"{explanation} {fix_note}"
	return {
		"status": status,
		"failed_node": failed_node,
		"cause_code": cause,
		"explanation": explanation,
		"evidence": evidence,
		"suggested_patch": {"ops": list(ops)},
		"confidence": confidence,
	}
