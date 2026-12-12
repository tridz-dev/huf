"""get_shadow_agreement / get_followed_advice: Shadow/Advise outcome correlation."""

from __future__ import annotations

from collections import Counter
from typing import Any

import frappe

from huf.ai.decision import service

from huf.ai.decision.evaluation.common import (
	MEASURABLE_SURFACES,
	_CORRELATION_FIELDS,
	_DEFAULT_ROW_LIMIT,
	_resolve_date_range,
	_row_top_candidate,
)


def _actual_model_for_agent_run(agent_run: str | None) -> str | None:
	if not agent_run:
		return None
	return frappe.db.get_value("Agent Run", agent_run, "model")


def _actual_tools_for_agent_run(agent_run: str | None) -> set[str]:
	if not agent_run:
		return set()
	tools = frappe.get_list("Agent Tool Call", filters={"agent_run": agent_run}, pluck="tool")
	return {tool for tool in tools if tool}


def _correlate_row(row: dict) -> tuple[bool, bool | None]:
	"""Return ``(measurable, matched)`` for one Decision Call row.

	``matched`` is only meaningful when ``measurable`` is True. See ``MEASURABLE_SURFACES`` /
	module docstring for exactly what each surface compares.
	"""
	surface = row.get("surface")
	if surface not in MEASURABLE_SURFACES:
		return False, None

	top_candidate = _row_top_candidate(row.get("answer_json"))
	if top_candidate is None:
		# The call produced no scoreable answer (fallback/no-match) -- there is nothing to
		# compare, so this row is not measurable rather than counted as a mismatch.
		return False, None

	if surface == "Model Routing":
		actual_model = _actual_model_for_agent_run(row.get("agent_run"))
		if not actual_model:
			return False, None
		return True, top_candidate == actual_model

	if surface == "Tool Selection":
		actual_tools = _actual_tools_for_agent_run(row.get("agent_run"))
		if not actual_tools:
			return False, None
		return True, top_candidate in actual_tools

	return False, None  # pragma: no cover - MEASURABLE_SURFACES guards this


def _evaluate_binding_calls(
	*,
	mode: str,
	policy: str | None,
	agent: str | None,
	agent_run: str | None,
	surface: str | None,
	from_date: Any,
	to_date: Any,
	limit: int,
) -> dict:
	"""Shared core for ``get_shadow_agreement`` (``mode="Shadow"``) and ``get_followed_advice``
	(``mode="Advise"``): fetch matching Decision Calls, correlate each to an actual outcome
	where a measurable surface allows it, and report per-surface breakdowns.
	"""
	from_dt, to_dt = _resolve_date_range(from_date, to_date)

	filters: dict[str, Any] = {"mode": mode, "status": "success", "started_at": ["between", [from_dt, to_dt]]}
	if policy:
		filters["policy"] = policy
	if agent:
		filters["agent"] = agent
	if agent_run:
		filters["agent_run"] = agent_run
	if surface:
		filters["surface"] = surface

	rows = frappe.get_list(
		"Decision Call",
		filters=filters,
		fields=list(_CORRELATION_FIELDS),
		order_by="started_at asc",
		limit_page_length=limit,
	)

	by_surface: dict[str, dict] = {}
	unmeasured_surfaces: Counter[str] = Counter()

	for row in rows:
		row_surface = row.get("surface") or "unknown"
		measurable, matched = _correlate_row(row)
		bucket = by_surface.setdefault(
			row_surface,
			{
				"sampled": 0,
				"measurable": 0,
				"matched": 0,
				"would_have_fallback": 0,
			},
		)
		bucket["sampled"] += 1
		if row.get("fallback_action"):
			bucket["would_have_fallback"] += 1
		if measurable:
			bucket["measurable"] += 1
			if matched:
				bucket["matched"] += 1
		elif row_surface not in MEASURABLE_SURFACES:
			unmeasured_surfaces[row_surface] += 1

	by_surface_response = {}
	for surface_name, bucket in by_surface.items():
		rate = (bucket["matched"] / bucket["measurable"]) if bucket["measurable"] else None
		fallback_rate = (bucket["would_have_fallback"] / bucket["sampled"]) if bucket["sampled"] else None
		by_surface_response[surface_name] = {
			"sampled": bucket["sampled"],
			"measurable": bucket["measurable"],
			"rate": rate,
			"would_have_fallback_rate": fallback_rate,
			"method": MEASURABLE_SURFACES.get(surface_name),
		}

	return {
		"mode": mode,
		"policy": policy,
		"agent": agent,
		"agent_run": agent_run,
		"surface": surface,
		"from_date": str(from_dt),
		"to_date": str(to_dt),
		"sample_size": len(rows),
		"sample_capped": len(rows) >= limit,
		"measurable_surfaces": dict(MEASURABLE_SURFACES),
		"by_surface": by_surface_response,
		"not_measurable": {
			name: {
				"sampled": count,
				"reason": (
					"No actual-outcome field/doctype is correlated for this surface yet -- see "
					"huf.ai.decision.evaluation module docstring."
				),
			}
			for name, count in unmeasured_surfaces.items()
		},
	}


def get_shadow_agreement(
	*,
	policy: str | None = None,
	agent: str | None = None,
	agent_run: str | None = None,
	surface: str | None = None,
	from_date: Any = None,
	to_date: Any = None,
	limit: int = _DEFAULT_ROW_LIMIT,
) -> dict:
	"""Shadow agreement per surface: Shadow Decision Call top candidate vs actual outcome.

	"Per binding" from the acceptance clause is expressed here as filtering by
	``policy``/``agent``/``agent_run``/``surface`` (a binding is exactly the tuple
	(agent, surface, policy) -- there is no separate binding docname to key off of, child table
	rows are unnamed beyond their own hash). Pass ``agent`` (+ optionally ``surface``) to scope
	to one Agent's bindings, or ``policy`` to scope across every agent/surface using that policy.

	See the module docstring for exactly what "agreement" can and cannot measure today
	(``shadow_of`` is never populated by any caller; only Model Routing and Tool Selection have
	a correlatable actual-outcome field).
	"""
	return _evaluate_binding_calls(
		mode=service.MODE_SHADOW,
		policy=policy,
		agent=agent,
		agent_run=agent_run,
		surface=surface,
		from_date=from_date,
		to_date=to_date,
		limit=limit,
	)


def get_followed_advice(
	*,
	policy: str | None = None,
	agent: str | None = None,
	agent_run: str | None = None,
	surface: str | None = None,
	from_date: Any = None,
	to_date: Any = None,
	limit: int = _DEFAULT_ROW_LIMIT,
) -> dict:
	"""Followed-advice rate per surface: Advise Decision Call top-suggested candidate vs what the
	LLM/agent actually used afterward, for the same surfaces ``get_shadow_agreement`` can
	correlate (only Tool Selection is both Advise-eligible, ``binding.ADVISE_SURFACES``, and
	measurable, ``MEASURABLE_SURFACES`` -- Model Routing is Shadow/Enforce-only, so it never
	appears here; Skill Selection/Procedure Selection/Agent Routing/RAG Filter are Advise-eligible
	but have no actual-outcome field to correlate against, so they always land in
	``not_measurable``).
	"""
	return _evaluate_binding_calls(
		mode=service.MODE_ADVISE,
		policy=policy,
		agent=agent,
		agent_run=agent_run,
		surface=surface,
		from_date=from_date,
		to_date=to_date,
		limit=limit,
	)


# -- replay_policy --------------------------------------------------------------------------
