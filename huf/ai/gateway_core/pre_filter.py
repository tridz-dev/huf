"""Optional Decision Runtime classification pass for inbound Gateway events.

Runs after admission/routing have accepted and queued an event and before
``process_gateway_event`` starts any Agent/Flow work. ``Gateway.pre_filter_policy``
is a ``Decision Policy`` whose single ``select`` question is authored with exactly
the option ids ``"spam"`` and ``"no_agent_needed"`` (any other id is treated as no
match); its candidates are the policy's own options.

Kill switch: ``service.run_policy`` returns ``DISABLED`` when
``Agent Settings.decision_runtime_enabled`` is off, which is not a success, so the
event routes exactly as if the pre-filter were Off and nothing is written, sent or
enqueued here.
"""

from __future__ import annotations

import frappe

from huf.ai.gateway_core.redaction import _redact_error_text


def run_gateway_pre_filter(gateway, event) -> dict | None:
    """Return a ``process_gateway_event``-shaped result to short-circuit, or ``None`` to continue.

    ``None`` is also the fallback for Off/no policy, Shadow (never gates), any
    non-success result (disabled, timeout, budget, failed), an unrecognized answer,
    or any exception. A Decision Runtime failure must never block a gateway message.
    """
    # getattr with defaults: older callers and tests build the gateway as a bare namespace.
    mode = getattr(gateway, "pre_filter_mode", None)
    policy = getattr(gateway, "pre_filter_policy", None)
    if not mode or mode == "Off" or not policy:
        return None

    try:
        from huf.ai.decision import service
        from huf.ai.decision.types import CandidateSource, DecisionOrigin, DecisionStatus

        state = {
            "message_text": event.message_text,
            "sender_id": event.sender_id,
            "conversation_id": event.conversation_id,
            "thread_id": event.thread_id,
            "provider": gateway.provider,
        }
        origin = DecisionOrigin(origin_type="Gateway", owner_user=gateway.execution_user)
        result = service.run_policy(
            policy,
            state=state,
            mode=mode,
            surface="gateway",
            candidate_source=CandidateSource.POLICY_OPTIONS,
            origin=origin,
        )

        if mode == "Shadow":
            # Shadow enqueues a background job and never gates the surface.
            return None

        if result.status != DecisionStatus.SUCCESS or result.response is None:
            return None

        answer = next(iter(result.response.answers.values()), None)
        if answer is None:
            return None

        if answer.value == "spam":
            error_message = "Rejected by gateway pre-filter: message classified as spam."
            if result.decision_call:
                error_message += f" (decision_call={result.decision_call})"
            event.db_set({"status": "Rejected", "error_message": error_message})
            return {"event_name": event.name, "status": "Rejected"}

        if answer.value == "no_agent_needed":
            reply_text = (getattr(gateway, "pre_filter_no_agent_reply", None) or "").strip()
            if not reply_text:
                return None
            from huf.ai import gateway_service as svc
            from huf.ai.gateway_webhook import send_gateway_reply

            svc._throttle_outbound_send(gateway.name, svc._outbound_rate_cap(gateway.provider))
            delivery = send_gateway_reply(gateway, event, reply_text)
            event.db_set({"status": "Succeeded"})
            return {
                "event_name": event.name,
                "status": "Succeeded",
                "provider_message_id": delivery.provider_message_id,
            }

        return None
    except Exception:
        message = _redact_error_text(frappe.get_traceback())
        frappe.log_error(message, "Gateway pre-filter failed")
        return None
