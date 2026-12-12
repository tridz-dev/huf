"""Tool Selection decision applied to the lazy-discovery tool lists (T4.02, PLAN.md section 3.6).

Enforce reranks/narrows the groups or matches; Advise appends a labelled hint;
Off/Shadow/errors keep the original list unchanged.
"""

import frappe

from huf.ai.decision.agent_surfaces import build_surface_state, decide_for_surface
from huf.ai.decision.types import CandidateSource, DecisionOrigin, Option


def _build_origin(kwargs: dict) -> DecisionOrigin:
    """Build a DecisionOrigin for Tool Selection from the run context in kwargs.

    Expects agent_run_id and conversation_id from the huf run context (PLAN.md §3.6).
    """
    return DecisionOrigin(
        origin_type="Agent Run",
        agent_run=kwargs.get("agent_run_id"),
        conversation=kwargs.get("conversation_id"),
        owner_user=frappe.session.user,
    )


def _apply_tool_selection_decision(agent, result: list, kwargs: dict) -> list | None:
    """Apply Tool Selection decision binding if present: reorder/narrow groups or append hint.

    Returns a modified result list (Enforce mode), a result list with hint appended (Advise),
    or None (Off/Shadow/error) to keep the original result unchanged.
    """
    if not result:
        return None

    # Build Option objects for each group (the group id is the "service" field)
    candidates = tuple(Option(entry["service"], entry.get("summary", "")) for entry in result)
    if not candidates:
        return None

    origin = _build_origin(kwargs)
    # T4.13: conversation_id/agent_run_id/request_text (the current user turn) from the run
    # context, plus this handler's own "query" key -- list_tool_groups has none.
    state = build_surface_state(kwargs, extra={"query": None})

    decision = decide_for_surface(
        agent,
        "Tool Selection",
        candidates,
        state,
        origin,
        candidate_source=CandidateSource.PERMISSION_FILTERED_TOOLS,
        candidate_resolver_id="tools.eligibility",
        top_n=None,  # No limit unless the binding specifies one
        hint_kind="tools",
    )

    if decision is None:
        return None

    if decision.hint:
        # Advise mode: append hint to the result
        result_copy = result.copy()
        result_copy.append({
            "service": "_decision_hint",
            "tool_count": 0,
            "summary": decision.hint,
        })
        return result_copy

    if decision.selected_ids:
        # Enforce mode: filter and reorder by selected_ids
        selected_set = set(decision.selected_ids)
        # Keep only entries whose service is in selected_ids, in the order of selected_ids
        result_by_service = {entry["service"]: entry for entry in result}
        reordered = []
        for service_id in decision.selected_ids:
            if service_id in result_by_service:
                reordered.append(result_by_service[service_id])
        return reordered if reordered else None

    return None


def _apply_tool_search_decision(agent, matches: list, kwargs: dict) -> list | None:
    """Apply Tool Selection decision binding if present: reorder/narrow tools or append hint.

    Returns a modified matches list (Enforce mode), a matches list with hint appended (Advise),
    or None (Off/Shadow/error) to keep the original matches unchanged.
    """
    if not matches:
        return None

    # Build Option objects for each tool match (the tool id is the "tool_name" field)
    candidates = tuple(Option(match["tool_name"], match.get("description", "")) for match in matches)
    if not candidates:
        return None

    origin = _build_origin(kwargs)
    # T4.13: conversation_id/agent_run_id/request_text (the current user turn) from the run
    # context, plus this handler's own "query" key.
    state = build_surface_state(kwargs, extra={"query": kwargs.get("query", "")})

    decision = decide_for_surface(
        agent,
        "Tool Selection",
        candidates,
        state,
        origin,
        candidate_source=CandidateSource.PERMISSION_FILTERED_TOOLS,
        candidate_resolver_id="tools.eligibility",
        top_n=None,  # No limit unless the binding specifies one
        hint_kind="tools",
    )

    if decision is None:
        return None

    if decision.hint:
        # Advise mode: append hint to the matches
        matches_copy = matches.copy()
        matches_copy.append({
            "tool_name": "_decision_hint",
            "service": "_decision",
            "description": decision.hint,
        })
        return matches_copy

    if decision.selected_ids:
        # Enforce mode: filter and reorder by selected_ids
        selected_set = set(decision.selected_ids)
        # Keep only matches whose tool_name is in selected_ids, in the order of selected_ids
        matches_by_name = {match["tool_name"]: match for match in matches}
        reordered = []
        for tool_name in decision.selected_ids:
            if tool_name in matches_by_name:
                reordered.append(matches_by_name[tool_name])
        return reordered if reordered else None

    return None
