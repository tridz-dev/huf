"""Shared constants and helpers for the Decision evaluation package."""

from __future__ import annotations

import json
import math
from datetime import timedelta
from typing import Any

from frappe.utils import get_datetime, now_datetime



# -- Surfaces this module can correlate a Shadow/Advise answer against a real outcome for -----
#
# See the module docstring's numbered limitation list for exactly why only these two, and what
# each one's correlation actually checks. Keys are `Decision Call.surface` values; values are a
# short machine/human-readable description surfaced in every response so a caller never has to
# read this source file to know what "measurable" means for a given surface.
MEASURABLE_SURFACES: dict[str, str] = {
	"Model Routing": "Top Shadow candidate (an AI Model docname) vs Agent Run.model for the same agent_run.",
	"Tool Selection": (
		"Top Shadow/Advise candidate vs the set of Agent Tool Call.tool values for the same "
		"agent_run. Only exact-matches tool-level candidates (huf.ai.tools.lazy_discovery."
		"handle_search_tools); group-level candidates (handle_list_tool_groups) will not match "
		"a tool name and are reported as no-match, not excluded -- see module docstring."
	),
}

#: DecisionStatus values (types.py) that represent the backend/provider itself failing, as
#: opposed to a policy-level fallback/no-match outcome. RATE_LIMITED is counted here rather than
#: as a timeout since it is a provider signal, not a deadline miss (IP §19.3 keeps
#: "backend_error_rate" and "timeout_rate" as separate rows).
_BACKEND_ERROR_STATUSES = frozenset({"unavailable", "authentication_failed", "invalid_response", "failed", "rate_limited"})
_TIMEOUT_STATUSES = frozenset({"timeout"})

#: Fields pulled per Decision Call row for get_policy_metrics. Kept to the non-admin-gated
#: summary columns (api._DECISION_CALL_LIST_FIELDS is the equivalent for list_decision_calls) --
#: answer_json is included because IP §19.3's "distribution by selected option" and
#: "no_match_rate" both need each row's answers, not just the summary status.
_METRICS_FIELDS = (
	"name", "status", "policy_version", "surface", "mode", "latency_ms", "input_tokens",
	"cost", "gate_result", "fallback_action", "answer_json", "started_at",
)

#: Fields pulled per Decision Call row for shadow-agreement / followed-advice correlation.
_CORRELATION_FIELDS = ("name", "surface", "mode", "agent_run", "answer_json", "fallback_action", "started_at")

#: Cap on rows fetched per call -- these are read-time aggregations over frappe.get_list, not
#: pre-aggregated SQL, so an unbounded window over a busy site would be an unbounded query. The
#: response reports `sample_capped` so a caller knows to narrow from_date/to_date rather than
#: silently trusting a partial window.
_DEFAULT_ROW_LIMIT = 5000


# -- Shared helpers -----------------------------------------------------------------------


def _resolve_date_range(from_date: Any, to_date: Any) -> tuple[Any, Any]:
	"""Default ``to_date`` to now and ``from_date`` to 7 days before it, like ``get_binding_stats``."""
	to_dt = get_datetime(to_date) if to_date else now_datetime()
	from_dt = get_datetime(from_date) if from_date else to_dt - timedelta(days=7)
	return from_dt, to_dt


def _parse_answers(answer_json: str | None) -> dict[str, dict]:
	"""Best-effort decode of a persisted ``Decision Call.answer_json`` blob.

	Never raises -- a malformed/missing blob (should not happen, but this module must not crash
	an evaluation read over one bad historical row) degrades to "no answers for this row".
	"""
	if not answer_json:
		return {}
	try:
		data = json.loads(answer_json)
	except (TypeError, ValueError):
		return {}
	return data if isinstance(data, dict) else {}


def _top_candidate_id(answer: dict) -> str | None:
	"""The highest-scored candidate id in one normalized answer dict, or ``None``.

	Mirrors ``agent_surfaces._narrow_to_subset``'s own reading of an answer: prefer
	``probabilities`` (score/select-with-scores), else a plain ``select`` answer's ``value``
	(skipping the explicit ``"none"`` sentinel, which is a real, meaningful answer -- "matched
	none of the candidates" -- not a candidate id to compare against an outcome).
	"""
	if not answer:
		return None
	probabilities = answer.get("probabilities")
	if isinstance(probabilities, dict) and probabilities:
		try:
			return max(probabilities, key=lambda candidate_id: probabilities[candidate_id])
		except (TypeError, ValueError):
			pass
	value = answer.get("value")
	if isinstance(value, str) and value and value != "none":
		return value
	return None


def _row_top_candidate(answer_json: str | None) -> str | None:
	"""The first answer's top candidate id for a Decision Call row (most policies ask one
	select/score question per surface; this reads whichever answer comes first if there is more
	than one)."""
	for answer in _parse_answers(answer_json).values():
		top = _top_candidate_id(answer)
		if top is not None:
			return top
	return None


def _percentile(sorted_values: list[float], pct: float) -> float | None:
	"""Nearest-rank percentile, same method as ``api.get_binding_stats``'s p95 calculation."""
	if not sorted_values:
		return None
	index = min(len(sorted_values) - 1, math.ceil(pct * len(sorted_values)) - 1)
	return sorted_values[index]


# -- get_policy_metrics ---------------------------------------------------------------------
