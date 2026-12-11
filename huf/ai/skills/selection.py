"""Skill Selection decision (T4.03, PLAN.md section 3.6, IP section 10.4).

``create_list_skills_tool`` / ``handle_list_skills`` (T4.03, PLAN.md §3.6 "Skill
Selection", IP §10.4) additionally apply the Agent's ``Skill Selection`` decision
binding, if any, as a **two-request** pattern:

- **Request 1 -- wide rank + gate**: one ``decide_for_surface`` call over every skill
  permitted on the agent, using truncated (~54 char) descriptions, asking for a top-N
  shortlist plus a gate signal (IP §10.4 "Request 1"). This is the only call made for
  Off/Shadow/error (falls straight back to the unmodified full list) and for Advise
  (the shortlist/gate answer becomes the hint appended to the full list; nothing is
  narrowed -- D18).
- **Request 2 -- shortlist rerank** (Enforce only, and only when Request 1's shortlist
  has more than one candidate): a second, independent ``service.run_policy`` call
  against the *same* resolved policy, now over only the shortlisted skills with full
  descriptions and the opening section of each skill's instructions (IP §10.4
  "Request 2"). ``decide_for_surface`` has no parameter for a caller-supplied latency
  override, so Request 2 is made via ``service.run_policy`` directly (documented
  choice per the T4.03 brief) with an explicit ``latency_budget_ms`` computed as the
  binding's configured budget minus Request 1's measured elapsed time -- the two
  requests together respect one Skill Selection budget rather than doubling it.

``list_skills`` remains available unnarrowed whenever the decision layer is Off,
disabled, erroring, or produces nothing usable -- it is always the escape hatch.
"""

import time
from typing import Optional

import frappe

from huf.ai.skills.auto_load import is_mcp_origin, mcp_preamble_line


SKILL_SELECTION_SURFACE = "Skill Selection"

# IP §10.4 "Request 1": truncation length used in the reference (TypeSafe) implementation.
_WIDE_DESCRIPTION_CHARS = 54
# IP §10.4 "Request 1": shortlist size ("top 3").
_SHORTLIST_TOP_N = 3
# IP §10.4 "Request 2": how much of a skill's own instructions counts as its "opening section".
_SHORTLIST_INSTRUCTIONS_PREVIEW_CHARS = 400
# PLAN.md §3.6 "Latency (D6)": per-surface default enforce budget for tool/skill/procedure
# selection, used when the binding has no `latency_budget_ms` override.
_DEFAULT_LATENCY_BUDGET_MS = 1500


def _skill_selection_origin(agent_name: str, conversation_id: Optional[str], agent_run_id: Optional[str]):
    from huf.ai.decision.types import DecisionOrigin

    try:
        owner_user = frappe.session.user
    except Exception:
        # frappe.session is a request-bound LocalProxy: outside a bound request/site
        # context (e.g. unit tests) accessing it raises RuntimeError, not AttributeError,
        # so a plain getattr(..., default) does not catch it.
        owner_user = None

    return DecisionOrigin(
        origin_type="Agent Run",
        agent=agent_name,
        agent_run=agent_run_id,
        conversation=conversation_id,
        owner_user=owner_user,
    )


def _skill_selection_state(
    agent_name: str,
    conversation_id: Optional[str],
    *,
    agent_run_id: Optional[str] = None,
    request_text: Optional[str] = None,
) -> dict:
    """State for the Skill Selection gate/rank questions.

    T4.13: delegates the run-context part (conversation_id / agent_run_id / the current
    user request, keyed ``"request"``) to ``agent_surfaces.build_surface_state`` -- same
    helper Tool Selection and Procedure Selection now use -- instead of this module's own
    conversation-lookup. ``request_text`` is normally the current turn's prompt, threaded
    in from ``AgentManager`` (see ``create_list_skills_tool``); when a caller has only a
    ``conversation_id`` (or omits ``request_text`` entirely), ``build_surface_state`` falls
    back to the same best-effort "latest user message" DB lookup this function used to do
    itself, so behavior for existing callers is unchanged.
    """
    from huf.ai.decision.agent_surfaces import build_surface_state

    kwargs = {"conversation_id": conversation_id, "agent_run_id": agent_run_id, "request_text": request_text}
    return build_surface_state(kwargs, extra={"agent_name": agent_name})


def _wide_skill_option(skill):
    from huf.ai.decision.types import Option

    description = (getattr(skill, "description", None) or "").strip()
    if description and is_mcp_origin(skill):
        # Remote text: labelled and quoted exactly like the shortlist option, cut to the budget first.
        return Option(id=skill.skill_name, description=mcp_preamble_line(skill, _WIDE_DESCRIPTION_CHARS))
    if len(description) > _WIDE_DESCRIPTION_CHARS:
        description = description[:_WIDE_DESCRIPTION_CHARS].rstrip()
    return Option(id=skill.skill_name, description=description)


def _shortlist_skill_option(skill):
    from huf.ai.decision.types import Option

    description = (getattr(skill, "description", None) or "").strip()
    if description and is_mcp_origin(skill):
        # Remote text: hand it to the selector labelled and quoted, like the prompt lines.
        description = mcp_preamble_line(skill)
    # MCP-origin instructions are remote text: never preview them to the selector LLM.
    instructions = "" if is_mcp_origin(skill) else (getattr(skill, "instructions", None) or "").strip()
    preview = instructions[:_SHORTLIST_INSTRUCTIONS_PREVIEW_CHARS]
    body = f"{description}\n{preview}" if description and preview else (description or preview)
    return Option(id=skill.skill_name, description=body)


def _narrow_response_to_ids(response, permitted_ids: tuple[str, ...]) -> tuple[str, ...]:
    """Turn a successful ``DecisionResponse`` into an ordered subset of ``permitted_ids``.

    Deliberately mirrors (but does not import, since it is a private helper)
    ``huf.ai.decision.agent_surfaces._narrow_to_subset``'s ordering rule: probability-
    scored answers first, plain ``select`` value treated as its own confidence (or 1.0),
    ties/unscored ids fall back to candidate order, ids outside ``permitted_ids`` are
    dropped rather than passed through (I-DR1).
    """
    permitted_set = set(permitted_ids)
    rank_of = {candidate_id: index for index, candidate_id in enumerate(permitted_ids)}
    scored: dict[str, float] = {}

    for answer in response.answers.values():
        probabilities = getattr(answer, "probabilities", None)
        if probabilities:
            for candidate_id, score in probabilities.items():
                if candidate_id in permitted_set and candidate_id not in scored and isinstance(score, (int, float)):
                    scored[candidate_id] = float(score)
        else:
            value = getattr(answer, "value", None)
            if isinstance(value, str) and value in permitted_set and value not in scored:
                confidence = getattr(answer, "confidence", None)
                scored[value] = confidence if confidence is not None else 1.0

    if not scored:
        return ()

    ordered = sorted(scored, key=lambda candidate_id: (-scored[candidate_id], rank_of[candidate_id]))
    return tuple(ordered)


def _configured_latency_budget_ms(agent_doc, resolved) -> int:
    for binding in getattr(agent_doc, "decision_bindings", None) or ():
        if (
            getattr(binding, "surface", None) == resolved.surface
            and getattr(binding, "policy", None) == resolved.policy
            and getattr(binding, "mode", None) == resolved.mode
        ):
            override = getattr(binding, "latency_budget_ms", None)
            if override:
                return int(override)
            break
    return _DEFAULT_LATENCY_BUDGET_MS


def _decide_skill_selection(agent_doc, skills, *, conversation_id=None, agent_run_id=None, request_text=None):
    """Run the Skill Selection two-request pattern (IP §10.4) for ``skills``.

    Returns ``None`` when there is nothing to do differently (Off, Shadow, disabled, any
    error/timeout, or a decision that produced nothing usable) -- callers keep the full,
    unmodified skill list, exactly as before T4.03. Otherwise returns a
    ``SurfaceDecision``: ``mode="Advise"`` with ``hint`` set (candidates unchanged,
    IP §10.4 request 1 only), or ``mode="Enforce"`` with ``selected_ids`` set (an ordered,
    non-empty subset of the input skills' ids -- IP §10.4 request 1, and request 2 when
    the shortlist has more than one candidate).
    """
    from huf.ai.decision import service
    from huf.ai.decision.agent_surfaces import SurfaceDecision, decide_for_surface
    from huf.ai.decision.binding import resolve_agent_decision_binding
    from huf.ai.decision.types import CandidateSource, DecisionStatus

    agent_name = getattr(agent_doc, "agent_name", None) or getattr(agent_doc, "name", None)
    origin = _skill_selection_origin(agent_name, conversation_id, agent_run_id)
    state = _skill_selection_state(
        agent_name, conversation_id, agent_run_id=agent_run_id, request_text=request_text
    )

    wide_candidates = tuple(_wide_skill_option(skill) for skill in skills)

    stage1_started = time.monotonic()
    wide_decision = decide_for_surface(
        agent_doc,
        SKILL_SELECTION_SURFACE,
        wide_candidates,
        state,
        origin,
        candidate_source=CandidateSource.PERMITTED_SKILLS,
        candidate_resolver_id="skill_loader.get_agent_skills",
        top_n=_SHORTLIST_TOP_N,
        hint_kind="skills",
    )
    stage1_elapsed_ms = (time.monotonic() - stage1_started) * 1000

    if wide_decision is None:
        return None  # Off / Shadow / disabled / error / timeout -- keep today's full list.

    if wide_decision.mode != service.MODE_ENFORCE:
        # Advise: full list is kept by the caller, hint is appended -- request 1 only.
        return wide_decision

    shortlist_ids = wide_decision.selected_ids or ()
    if len(shortlist_ids) <= 1:
        # Nothing to rerank: 0 or 1 candidate is already the final answer.
        return wide_decision

    by_id = {skill.skill_name: skill for skill in skills}
    shortlisted_skills = [by_id[skill_id] for skill_id in shortlist_ids if skill_id in by_id]
    if not shortlisted_skills:
        return wide_decision

    # Request 2 (shortlist rerank) is a second, independent service.run_policy call
    # against the same resolved policy -- decide_for_surface has no parameter to accept a
    # caller-supplied latency override, so the remaining share of the *same* configured
    # Skill Selection budget is computed here and passed straight through, rather than
    # letting a second decide_for_surface call apply the full budget again and double it.
    resolved = resolve_agent_decision_binding(agent_doc, SKILL_SELECTION_SURFACE)
    if resolved is None or resolved.mode != service.MODE_ENFORCE:
        # Binding changed/vanished between the two calls (race) -- request 1's shortlist
        # is still a valid, safe subset (I-DR1); just use it.
        return wide_decision

    total_budget_ms = _configured_latency_budget_ms(agent_doc, resolved)
    remaining_budget_ms = int(total_budget_ms - stage1_elapsed_ms)
    if remaining_budget_ms <= 0:
        return wide_decision

    shortlist_candidates = tuple(_shortlist_skill_option(skill) for skill in shortlisted_skills)

    try:
        result = service.run_policy(
            resolved.policy,
            state=state,
            candidates=shortlist_candidates,
            candidate_source=CandidateSource.PERMITTED_SKILLS,
            candidate_resolver_id="skill_loader.shortlist",
            mode=service.MODE_ENFORCE,
            surface=SKILL_SELECTION_SURFACE,
            origin=origin,
            latency_budget_ms=remaining_budget_ms,
        )
    except Exception as e:
        frappe.log_error(
            title="Skill Selection Decision Error",
            message=f"Shortlist rerank failed for agent '{agent_name}': {e!s}",
        )
        return wide_decision

    if result.status != DecisionStatus.SUCCESS or result.response is None or result.response.status != DecisionStatus.SUCCESS:
        return wide_decision

    permitted_ids = tuple(skill.skill_name for skill in shortlisted_skills)
    narrowed_ids = _narrow_response_to_ids(result.response, permitted_ids)
    if not narrowed_ids:
        return wide_decision

    return SurfaceDecision(
        mode=service.MODE_ENFORCE,
        selected_ids=narrowed_ids,
        hint=None,
        decision_call=result.decision_call or wide_decision.decision_call,
    )


def skill_selection_extra_args(agent_name, skills, conversation_id=None, agent_run_id=None, request_text=None, decide=None) -> dict:
	"""Handler ``extra_args`` for list_skills, with the Skill Selection result baked in."""
	extra_args = {"agent_name": agent_name}

	try:
		agent_doc = frappe.get_cached_doc("Agent", agent_name)
		decision = (decide or _decide_skill_selection)(
			agent_doc,
			skills,
			conversation_id=conversation_id,
			agent_run_id=agent_run_id,
			request_text=request_text,
		)
	except Exception as e:
		# Never let a decision-layer failure block skill discovery -- keep the full list.
		frappe.log_error(
			title="Skill Selection Decision Error",
			message=f"Skill Selection decision failed for agent '{agent_name}': {e!s}",
		)
		decision = None

	if decision is not None:
		from huf.ai.decision import service

		if decision.mode == service.MODE_ENFORCE and decision.selected_ids:
			extra_args["skill_selection_ids"] = list(decision.selected_ids)
		elif decision.hint:
			extra_args["skill_selection_hint"] = decision.hint
	return extra_args
