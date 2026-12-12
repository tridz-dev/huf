"""``router.decision`` Decision mode backed by a stored Decision Policy (``decision.policy``).

The policy path runs only while Agent Settings ``decision_runtime_enabled`` is on (the site kill
switch, default off). With it off the node follows ``uncertain_next``; nothing under the policy
service is called. The policy version is pinned per node in the run's persisted context
(see ``huf.ai.decision.ops.flow_adapter``).
"""

from __future__ import annotations

import frappe

from huf.ai.decision.flow_router import resolve_decision_route

SWITCH_OFF_REASON = "decision_runtime_disabled"


def uses_policy(decision: dict) -> bool:
	return isinstance((decision or {}).get("policy"), str) and bool(decision["policy"])


def runtime_enabled() -> bool:
	try:
		return bool(frappe.db.get_single_value("Agent Settings", "decision_runtime_enabled"))
	except Exception:  # noqa: BLE001 - an unreadable switch must fail closed
		return False


def exec_policy_route(flow_run, node: dict, decision: dict, settings: dict, candidates: list[dict], uncertain_next: str, minimum_confidence, ctx_dict: dict, *, router=None) -> dict:
	"""Route through the policy. Every failure goes to ``uncertain_next``; never sends."""
	if not runtime_enabled():
		return _route("uncertain", uncertain_next, SWITCH_OFF_REASON)
	if router is None:
		from huf.ai.decision.ops.flow_adapter import make_flow_decision_router

		router = make_flow_decision_router(flow_run, None)
	edges = [{"to": c["node_id"], "label": c["label"]} for c in candidates]
	config = {"policy": decision["policy"], "state_bindings": decision.get("state_bindings") or []}
	response = router(flow_run, node, config, ctx_dict, edges)
	route = resolve_decision_route(
		response,
		candidate_node_ids={c["node_id"] for c in candidates},
		uncertain_next=uncertain_next,
		minimum_confidence=minimum_confidence,
		branch_labels={c["label"]: c["node_id"] for c in candidates if c.get("label")},
	)
	out = _route(route["status"], route["next_node_id"], route["reason"])
	from huf.ai.decision.api.read import jsonable

	out["output"]["decision_trace"] = jsonable(_trace(decision["policy"], response, route))
	return out


def _route(status: str, next_node_id: str, reason: str) -> dict:
	return {
		"status": "success",
		"next_node_id": next_node_id,
		"output": {"decision": status, "reason": reason, "node_id": next_node_id},
	}


def _trace(policy: str, response, route: dict) -> dict:
	"""Compact per-node decision trace the run viewer shows (policy, answers, outcome, latency)."""
	answers = [
		{"question": qid, "value": getattr(a, "value", None), "confidence": getattr(a, "confidence", None)}
		for qid, a in (getattr(response, "answers", None) or {}).items()
	]
	status = route["status"]
	return {
		"policy": policy,
		"outcome": "answered" if status == "success" else "abstained",
		"answers": answers,
		"next_node_id": route["next_node_id"],
		"reason": route["reason"],
		"latency_ms": getattr(response, "latency_ms", None),
		"error_code": getattr(response, "error_code", None),
	}
