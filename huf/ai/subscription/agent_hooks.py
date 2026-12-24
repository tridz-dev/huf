"""Agent-run hooks for Subscription CLI passthrough.

`huf/ai/agent/integration.py` calls into this module at its entry points so the
passthrough logic lives here, not inline. Integration helpers are imported
lazily (`huf.ai.agent.integration` imports this package).
"""

from __future__ import annotations

import asyncio
import json

import frappe
from frappe.utils import now_datetime


# Canonical lifecycle status values. These must match the Agent Run doctype
# Select options (Queued/Started/Success/Failed/Waiting Authentication), the HTTP acknowledgement
# returned by run_agent_sync, and the frontend AgentRunStatusEvent union in
# frontend/src/hooks/useChatSocket.tsx. Callers may pass lowercase; the wire
# contract is always canonical.
_RUN_STATUS_CANONICAL = {
    "queued": "Queued",
    "started": "Started",
    "success": "Success",
    "failed": "Failed",
    "waiting_authentication": "Waiting Authentication",
}


def _canonical_run_status(status):
    """Map a lifecycle status to its canonical (doctype) spelling."""
    if isinstance(status, str):
        return _RUN_STATUS_CANONICAL.get(status.strip().lower(), status)
    return status


_STREAM_POLL_INTERVAL_SECONDS = 1.0
_STREAM_POLL_TIMEOUT_SECONDS = 600
_STREAM_TERMINAL_STATUSES = ("Success", "Failed", "Waiting Authentication")


async def run_subscription_stream_interim(
    *,
    agent_name,
    agent_doc,
    conversation,
    conv_manager,
    prompt,
    resolved_provider,
    resolved_model,
    resolved_prompt_template,
    prompt_template,
    prompt_version,
    parent_conversation_id,
    invoked_by_agent,
    prompt_cache_options,
    files,
    skip_user_message,
    channel_id,
    external_id,
    response_format=None,
    client_idempotency_key,
    **_unused,
):
    """Interim streaming design for Subscription CLI passthrough runs (Track-Item: T-06-C).

    `run_agent_stream()` has no conversation lock of its own today (see
    RESEARCH_NOTES.md §3.3) — only `run_agent_sync()`'s queue-first path is
    serialized per conversation via `_run_queued_agent`'s Redis lock. Rather
    than inventing a SECOND lock for the streaming entrypoint (explicitly
    against the review's recommendation), this function converts a streaming
    passthrough request into a normal Queued Agent Run and hands it to the
    EXISTING drainer (`_enqueue_drain` / `_run_queued_agent`), which executes
    it under that one lock via `_execute_agent_run` — the same function the
    sync path uses, and which already carries the passthrough branch above.

    Interim simplification (documented per the task's guidance — a later task
    may refine this): because the drainer runs in a background job, this
    generator cannot receive the adapter's output inline. Instead it polls the
    Agent Run row until it reaches a terminal status and yields the existing
    stream chunk vocabulary (`error` / `complete`) once. It does NOT emit
    incremental `delta` chunks — subscription passthrough delivery is buffered
    only (see `streaming.py` docstring), so there is nothing to stream
    incrementally, and realtime `agent_run_status` events (emitted by
    `SubscriptionPassthroughExecutor.execute()` via `streaming.py`) are the
    channel a socket-subscribed client should prefer over polling this
    generator's chunks.
    """
    from huf.ai.agent import integration as ai

    if client_idempotency_key:
        existing_run_name = frappe.db.get_value(
            "Agent Run",
            {"conversation": conversation.name, "idempotency_key": client_idempotency_key},
            "name",
        )
        if existing_run_name:
            existing_run = frappe.get_doc("Agent Run", existing_run_name)
            yield {
                "type": "duplicate_request",
                "success": True,
                "status": existing_run.status,
                "response": existing_run.response if existing_run.status == "Success" else None,
                "agent_run_id": existing_run.name,
                "conversation_id": existing_run.conversation,
            }
            return

    if not frappe.has_permission("Agent Run", "create"):
        yield {"type": "error", "error": "You do not have permission to create an Agent Run."}
        return

    frappe.db.set_value("Agent Conversation", conversation.name, "model", resolved_model)

    sequence = ai._next_run_sequence(conversation.name)
    runtime_context = {
        "channel_id": channel_id,
        "external_id": external_id,
        "response_format": response_format,
        "prompt_template": prompt_template,
        "prompt_version": prompt_version,
        "resolved_prompt_template": resolved_prompt_template,
        "parent_conversation_id": parent_conversation_id,
        "invoked_by_agent": invoked_by_agent,
        "prompt_cache_options": prompt_cache_options,
        "files": files,
        "skip_user_message": skip_user_message,
    }
    run_doc_data = {
        "doctype": "Agent Run",
        "agent": agent_name,
        "status": "Queued",
        "conversation": conversation.name,
        "prompt": prompt,
        "prompt_template": resolved_prompt_template,
        "model": resolved_model,
        "provider": resolved_provider,
        "sequence": sequence,
        "runtime_context": frappe.as_json(runtime_context),
    }
    if client_idempotency_key:
        run_doc_data["idempotency_key"] = client_idempotency_key

    run_doc = frappe.get_doc(run_doc_data)
    run_doc.insert()
    ai.safe_commit()

    ai._enqueue_drain(conversation.name)
    ai._emit_run_lifecycle_event(run_doc, conversation, "queued")
    ai.safe_commit()

    elapsed = 0.0
    while elapsed < _STREAM_POLL_TIMEOUT_SECONDS:
        await asyncio.sleep(_STREAM_POLL_INTERVAL_SECONDS)
        elapsed += _STREAM_POLL_INTERVAL_SECONDS
        frappe.db.commit()  # nosemgrep: refresh read view of a row another worker/job updates
        status, response, error_message = frappe.db.get_value(
            "Agent Run", run_doc.name, ["status", "response", "error_message"]
        )
        if status not in _STREAM_TERMINAL_STATUSES:
            continue

        if status == "Success":
            yield {
                "type": "complete",
                "conversation_id": conversation.name,
                "response": response,
                "full_response": response,
                "success": True,
                "agent_run_id": run_doc.name,
                "session_id": conv_manager.session_id,
                "provider": resolved_provider,
                "status": status,
            }
            return

        if status == "Waiting Authentication":
            yield {
                "type": "subscription_auth_required",
                "conversation_id": conversation.name,
                "agent_run_id": run_doc.name,
                "status": status,
            }
            return

        yield {
            "type": "error",
            "error": error_message or response or "Subscription run failed",
            "success": False,
            "agent_run_id": run_doc.name,
            "conversation_id": conversation.name,
            "status": status,
        }
        return

    yield {
        "type": "error",
        "error": "Timed out waiting for subscription run to complete",
        "success": False,
        "agent_run_id": run_doc.name,
        "conversation_id": conversation.name,
    }


def skip_summarization(conversation_name) -> bool:
    """Passthrough conversations hold no HUF-visible history to summarize."""
    from huf.ai.subscription.executor import is_subscription_passthrough_conversation

    return bool(is_subscription_passthrough_conversation(conversation_name))


def is_passthrough_title(conversation_name) -> bool:
    """True when the title comes from the first message rather than an LLM call."""
    return skip_summarization(conversation_name)


def title_from_first_message(conversation_name, history) -> str | None:
    """Truncated first-user-message title for a passthrough conversation (no LLM call)."""
    from huf.ai.agent import integration as ai

    first_user_text = None
    for message in history:
        if message.get("role") == "user":
            content = message.get("content")
            first_user_text = content if isinstance(content, str) else json.dumps(content)
            break
    if not first_user_text:
        return None
    title = first_user_text.strip()[:60]
    if len(first_user_text.strip()) > 60:
        title = title.rstrip() + "\u2026"
    if title:
        frappe.db.set_value("Agent Conversation", conversation_name, "title", title)
        frappe.db.commit()  # nosemgrep: justified background-job commit
        ai._emit_conversation_title_updated(conversation_name, title)
    return title or None


def parked_runtime_name(run) -> str | None:
    """Subscription Runtime a run is parked on while waiting for authentication."""
    if run.status == "Waiting Authentication" and run.conversation:
        return frappe.db.get_value("Agent Conversation", run.conversation, "subscription_runtime")
    return None


def queued_run_filters(conversation_id) -> dict:
    """Filters for the next claimable Queued run.

    A "Waiting Authentication" run parks without changing its `sequence`; only a Queued run
    sorting strictly before it may be claimed, so later turns never overtake the parked one.
    """
    blocking_sequence = frappe.db.get_value(
        "Agent Run",
        filters={"conversation": conversation_id, "status": "Waiting Authentication"},
        fieldname="sequence",
        order_by="sequence asc",
    )
    filters = {"conversation": conversation_id, "status": "Queued"}
    if blocking_sequence is not None:
        filters["sequence"] = ("<", blocking_sequence)
    return filters


def run_passthrough_if_subscription(
    *, agent_doc, agent_name, run_id, conversation_id, resolved_provider, resolved_model,
    resolved_model_name, prompt, files, skip_user_message, channel_id, external_id, **_unused,
):
    """Execute the run through the CLI when the provider is a Subscription CLI provider.

    Must run before history fetch and AgentManager construction: a passthrough run never builds
    knowledge/memory context, tool schemas or MCP config. Returns None for any other provider.
    """
    from huf.ai.agent import integration as ai
    from huf.ai.subscription.executor import SubscriptionPassthroughExecutor, is_subscription_cli_provider

    if not is_subscription_cli_provider(resolved_provider):
        return None
    provider_doc = frappe.get_doc("AI Provider", resolved_provider)
    conversation = frappe.get_doc("Agent Conversation", conversation_id)
    run_doc = frappe.get_doc("Agent Run", run_id)
    ai.set_current_budget(ai.RunBudget.from_run_doc(run_doc))
    frappe.flags.huf_current_agent_run_id = run_doc.name
    # Set at the start, so that a refused, failed or cancelled run is not counted as an API run.
    frappe.db.set_value(
        "Agent Run",
        run_doc.name,
        {"status": "Started", "start_time": now_datetime(), "billing_mode": "subscription"},
        update_modified=True,
    )
    ai._emit_run_lifecycle_event(run_doc, conversation, "started")
    ai.safe_commit()
    if not skip_user_message and prompt and not str(prompt).startswith("[SILENT_TRIGGER]"):
        if not frappe.db.exists("Agent Message", {"agent_run": run_doc.name, "role": "user"}):
            ai.ConversationManager(agent_name=agent_name, channel=channel_id, external_id=external_id).add_message(
                conversation, "user", prompt, resolved_provider, resolved_model, agent_name, run_doc.name
            )
            ai.safe_commit()
    # AI Model.runtime_model_name is the identifier the CLI's `--model` accepts; fall back to the display name.
    runtime_model_name = frappe.get_cached_value("AI Model", resolved_model, "runtime_model_name")
    return SubscriptionPassthroughExecutor.execute(
        agent_doc=agent_doc,
        run_doc=run_doc,
        conversation=conversation,
        provider_doc=provider_doc,
        prompt=prompt or "",
        files=files,
        model_override=runtime_model_name or resolved_model_name,
    )
