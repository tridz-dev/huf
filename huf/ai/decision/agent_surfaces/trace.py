"""``DecisionTrace`` producer (contract section 2.5).

Every ``decide`` tool result and every agent-surface decision that runs inside a chat turn
builds one of these. It is a plain JSON-safe dict so it can ride in a tool result under the
``decision_trace`` key and in the streamed ``decision.trace`` run event without any further
shaping. Consumers render it as-is and never call the backend to rebuild it.
"""

from __future__ import annotations

from typing import Any

from huf.ai.decision.types import DecisionResponse, DecisionStatus, ServiceResult

#: ``Agent Decision Binding.surface`` option -> contract trace ``surface`` key.
SURFACE_KEYS: dict[str, str] = {
	"Agent Tool": "agent_tool",
	"Tool Selection": "tool_selection",
	"RAG Filter": "rag_filter",
	"Model Routing": "model_routing",
	"Input Guardrail": "guardrail_input",
	"Output Guardrail": "guardrail_output",
	"Context Relevance": "context_relevance",
	"Output Verification": "output_verification",
	"Agent Routing": "agent_routing",
	"Skill Selection": "skill_selection",
	"Procedure Selection": "procedure_selection",
}

#: ``Agent Decision Binding.mode`` -> contract trace ``mode``.
MODE_KEYS: dict[str, str] = {"Shadow": "shadow", "Advise": "advise", "Enforce": "enforce"}

TRACE_OUTCOMES = ("answered", "abstained", "error", "blocked")


def _trace_cost(response: DecisionResponse | None) -> float | None:
	if response is None:
		return None
	return response.usage.measured_cost


def _outcome(result: ServiceResult | None, blocked: bool) -> str:
	if blocked:
		return "blocked"
	if result is None or result.response is None:
		return "error"
	response = result.response
	if response.status != DecisionStatus.SUCCESS:
		return "error"
	return "answered" if response.answers else "abstained"


def build_decision_trace(
	*,
	policy: str,
	surface: str,
	mode: str,
	result: ServiceResult | None,
	policy_version: int | None = None,
	blocked: bool = False,
	reveal_answers: bool = True,
) -> dict[str, Any]:
	"""Build the contract 2.5 trace for one decision.

	``reveal_answers=False`` (Shadow mode) keeps ``answers`` empty so a trace can never leak
	a shadow answer to the model while still recording the call and its linkage.
	"""
	response = result.response if result is not None else None
	answers: list[dict[str, Any]] = []
	if reveal_answers and response is not None:
		for question_id, answer in response.answers.items():
			answers.append({"question": question_id, "value": answer.value, "confidence": answer.confidence})
	latency = response.latency_ms if response is not None else None
	error_code = response.error_code if response is not None else None
	outcome = _outcome(result, blocked)
	if outcome == "error" and error_code is None and result is not None and result.status is not None:
		error_code = str(getattr(result.status, "value", result.status))
	return {
		"decision_call": result.decision_call if result is not None else None,
		"policy": policy,
		"policy_version": policy_version,
		"surface": SURFACE_KEYS.get(surface, surface),
		"mode": MODE_KEYS.get(mode, str(mode).lower()),
		"outcome": outcome,
		"answers": answers,
		"deployment": response.identity.deployment if response is not None else None,
		"latency_ms": int(round(latency)) if latency is not None else None,
		"cost": _trace_cost(response),
		"error_code": error_code if outcome in ("error", "blocked") else None,
	}


def policy_version_number(policy: str) -> int | None:
	"""Published version number of ``policy`` (best effort, never raises)."""
	try:
		import frappe

		current = frappe.db.get_value("Decision Policy", policy, "current_version")
		if not current:
			return None
		value = frappe.db.get_value("Decision Policy Version", current, "version_number")
		return int(value) if value is not None else None
	except Exception:  # noqa: BLE001 - trace metadata only
		return None


def emit_trace(trace: dict[str, Any], conversation: str | None, user: str | None = None) -> None:
	"""Stream ``trace`` as a ``decision.trace`` run event on the conversation channel.

	No-op without a conversation. Never raises: the trace also rides in the tool result.
	"""
	if not conversation:
		return
	try:
		import frappe

		frappe.publish_realtime(
			event=f"conversation:{conversation}",
			message={"type": "decision.trace", "conversation_id": conversation, "decision_trace": trace},
			user=user or frappe.session.user,
		)
	except Exception:  # noqa: BLE001 - realtime is best effort
		pass
