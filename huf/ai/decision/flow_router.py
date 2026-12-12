"""Routing contract for Flow ``router.decision`` nodes."""

from __future__ import annotations

import math
from typing import Any

from huf.ai.decision.types import DecisionResponse, DecisionStatus


def resolve_decision_route(
	response: DecisionResponse,
	*,
	candidate_node_ids: set[str],
	uncertain_next: str | None = None,
	minimum_confidence: float | None = None,
	branch_labels: dict[str, str] | None = None,
) -> dict[str, Any]:
	"""Convert a normalized Decision response into a bounded Flow route."""
	if response.status != DecisionStatus.SUCCESS:
		return {"status": "uncertain", "next_node_id": uncertain_next, "reason": response.error_code or "decision_failed"}
	answer = next(iter(response.answers.values()), None)
	if answer is None:
		return {"status": "uncertain", "next_node_id": uncertain_next, "reason": "decision_missing_answer"}
	if minimum_confidence is not None and (
		math.isnan(minimum_confidence)
		or answer.confidence is None
		or math.isnan(answer.confidence)
		or answer.confidence < minimum_confidence
	):
		return {"status": "uncertain", "next_node_id": uncertain_next, "reason": "decision_low_confidence"}
	selected = answer.value if isinstance(answer.value, str) else None
	if selected is not None:
		# The saved label -> target mapping wins over a step id that happens to equal the answer.
		selected = _by_label(selected, branch_labels, candidate_node_ids) or selected
	if selected not in candidate_node_ids:
		return {"status": "uncertain", "next_node_id": uncertain_next, "reason": "decision_invalid_route"}
	return {"status": "success", "next_node_id": selected, "reason": "decision_selected"}


def _by_label(value: str, branch_labels: dict[str, str] | None, candidate_node_ids: set[str]) -> str | None:
	"""Step id of the branch whose label equals ``value`` (case-insensitive), when it is a candidate."""
	wanted = value.strip().lower()
	for label, node_id in (branch_labels or {}).items():
		if isinstance(label, str) and label.strip().lower() == wanted and node_id in candidate_node_ids:
			return node_id
	return None
