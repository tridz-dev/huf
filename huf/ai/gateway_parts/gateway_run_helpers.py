"""Small pure helpers for gateway events (moved verbatim from gateway_service.py)."""

from __future__ import annotations

import json
from typing import Any

from huf.ai.gateway_core.redaction import _redact_error_text

NO_REPLY_SENTINEL = "<NO_REPLY>"  # same value as gateway_service.NO_REPLY_SENTINEL


def _agent_run_failure(result) -> tuple[str, str] | None:
    """Return ``(error_code, short_reason)`` when an agent run did not produce a sendable reply.

    A failed run (``success`` False / ``error`` set), a non-dict result or an empty response
    must never reach the customer. ``error_code`` is ``provider_<kind>`` when the provider
    failure was classified, otherwise ``agent_run_failed``.
    """
    if not isinstance(result, dict):
        return "agent_run_failed", "The agent run returned no result."
    if result.get("success") is False or (result.get("error") and not result.get("response")):
        kind = str(result.get("error_kind") or "")
        code = f"provider_{kind}" if kind and kind != "unknown" else "agent_run_failed"
        reason = _redact_error_text(str(result.get("error") or "The agent run failed."))
        return code, reason
    response = result.get("response")
    if (not response or not str(response).strip()) and result.get("delivered_reply"):
        return None  # a send tool already delivered a message to the chat; an empty final text is fine
    if not response or not str(response).strip():
        return "agent_run_failed", "Gateway agent run completed without a text response."
    return None


def _outbound_rate_cap(provider: str | None) -> float | None:
    """Resolve the declared outbound rate cap for a Gateway's provider without
    instantiating its adapter (capabilities is a class-level attribute, so no
    credentials are needed just to read the declared limit)."""
    if not provider:
        return None
    try:
        from huf.ai.gateway_webhook import _adapter_class_for_provider

        adapter_cls = _adapter_class_for_provider(provider)
        return adapter_cls.capabilities.max_outbound_messages_per_second
    except Exception:
        return None


def _replay_context(event) -> dict[str, Any]:
    raw = event.raw_payload
    if isinstance(raw, (str, bytes)):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = {}
    saved = raw.get("_replay_context") if isinstance(raw, dict) else None
    if isinstance(saved, dict):
        return saved
    return {
        "kind": "message",
        "sender_id": event.sender_id or "",
        "conversation_id": event.conversation_id or "",
        "thread_id": event.thread_id or "",
        "message_text": event.message_text or "",
    }


def _is_reaction_event(event) -> bool:
    raw = event.get("raw_payload")
    if isinstance(raw, (str, bytes)):
        try:
            raw = json.loads(raw)
        except ValueError:
            return False
    return isinstance(raw, dict) and raw.get("kind") == "reaction"


def _is_no_reply(response) -> bool:
    """The whole agent message is the ``<NO_REPLY>`` sentinel (case-insensitive): send nothing."""
    return isinstance(response, str) and response.strip().upper() == NO_REPLY_SENTINEL
