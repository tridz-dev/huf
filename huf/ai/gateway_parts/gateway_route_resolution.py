"""Gateway route resolution (moved verbatim from gateway_service.py).

Helpers from gateway_service are imported inside the function so patches on that module still apply.
"""

from __future__ import annotations

from typing import Any

from huf.ai.gateway_parts.service_frappe import frappe


_SOLUTION_MATCH_TYPES = ("Keyword", "Ad or link tag", "Catch-all")


def _binding_uses_solutions(binding) -> bool:
    return bool(
        getattr(binding, "match_type", None) in _SOLUTION_MATCH_TYPES
        or getattr(binding, "target_type", None) == "Triage"
        or getattr(binding, "solution", None)
    )


def _solution_is_live(solution: str | None) -> bool:
    if not solution:
        return True
    row = frappe.db.get_value("Solution", solution, ["status", "test_mode"], as_dict=True)
    return bool(row and row.status == "Live" and not row.test_mode)


def _route_from_decision(decision: dict) -> dict:
    """Map a solutions RouteDecision to the dict _continue_ingest consumes."""
    from huf.ai.gateway_service import _route_target

    if decision.get("reason") == "triage_prompt":
        return {
            "status": "Triage",
            "reason": "triage_prompt",
            "reply_text": decision.get("reply_text"),
            "solution": None,
        }
    target = _route_target(decision.get("target_type"), decision.get("agent"), decision.get("flow"))
    if not target:
        return {"status": "Unrouted", "reason": "No enabled route matches this message"}
    return {
        "status": "Queued",
        "binding": decision.get("binding"),
        **target,
        "solution": decision.get("solution"),
        "route_reason": decision.get("reason"),
    }


def resolve_gateway_route(
    gateway_name: str,
    context: dict[str, Any],
    *,
    referral_tag: str = "",
    button_payload: str = "",
    commit_pin: bool = False,
) -> dict:
    """Resolve the first enabled binding by priority, then the default route.

    No fuzzy matching is permitted.  A missing target is an explicit Unrouted
    result, which allows a provider adapter to safely remain silent or return a
    fixed help response without invoking a model.

    Gateways with any Keyword / Ad-tag / Catch-all / Triage / Solution-linked binding go through
    huf.ai.solutions (A5 order); legacy match types are then resolved here, without pinning.
    Other gateways behave exactly as before. ``commit_pin`` is True only on real ingest.
    """
    from huf.ai.gateway_service import _binding_matches, _route_target

    gateway = frappe.get_doc("Gateway", gateway_name)
    if not gateway.is_enabled:
        return {"status": "Rejected", "reason": "Gateway is disabled"}

    bindings = frappe.get_all(
        "Gateway Binding",
        filters={"gateway": gateway.name, "is_enabled": 1},
        fields=["name", "priority", "match_type", "match_value", "target_type", "agent", "flow", "solution"],
        order_by="priority asc, creation asc",
    )
    uses_solutions = any(_binding_uses_solutions(b) for b in bindings)
    contact = str(context.get("conversation_id") or context.get("sender_id") or "")
    if uses_solutions and contact:
        from huf.ai.solutions import service as solutions_service

        def _decide(**extra):
            return solutions_service.route_for_event(
                gateway.name,
                contact,
                str(context.get("message_text") or ""),
                referral_tag=referral_tag or "",
                button_payload=button_payload or "",
                commit_pin=commit_pin,
                **extra,
            )

        decision = _decide()
        if not decision.get("legacy_fallthrough"):
            return _route_from_decision(decision)
    else:
        decision = None

    for binding in bindings:
        if _binding_matches(binding, context):
            target = _route_target(binding.target_type, binding.agent, binding.flow)
            if not target:
                continue
            bsol = getattr(binding, "solution", None)
            if bsol and not _solution_is_live(bsol):
                continue
            route = {"status": "Queued", "binding": binding.name, **target}
            if bsol:
                route["solution"] = bsol
            return route

    if decision is not None:
        # legacy rules missed: continue with default / triage / unrouted (steps 7-9)
        return _route_from_decision(_decide(ignore_legacy=True))

    target = _route_target(gateway.default_target_type, gateway.default_agent, gateway.default_flow)
    if target:
        return {"status": "Queued", "binding": None, **target}
    return {"status": "Unrouted", "reason": "No enabled route matches this message"}
