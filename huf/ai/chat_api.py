import json

import frappe
from frappe import _
from huf.rate_limit_compat import compat_rate_limit

from huf.ai import guest_run
from huf.ai.agent.integration import run_agent_sync
from huf.ai.agent.access import assert_agent_access, assert_agent_allows_chat, has_agent_run_capability
from .conversation_manager import ConversationManager
from huf.permissions import has_capability


def _as_bool(value) -> bool:
    """Parse Frappe/API boolean values consistently."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return False


@frappe.whitelist(allow_guest=True)
@compat_rate_limit(key="agent_name", limit=20, seconds=60, ip_based=True, user_based=True)
def run_agent_sync_chat(
    agent_name: str,
    prompt: str = None,
    provider: str = None,
    model: str = None,
    channel_id: str = None,
    external_id: str = None,
    conversation_id: str = None,
    create_new=False,
    parent_run_id: str = None,
    orchestration_id: str = None,
    response_format=None,
    flow_run_id: str = None,
    flow_node_id: str = None,
    run_kind: str = None,
    prompt_template: str = None,
    prompt_version=None,
    parent_conversation_id: str = None,
    invoked_by_agent: str = None,
    prompt_cache_options=None,
    now=None,
    project: str = None,
):
    """Sync chat API with explicit new-conversation support.

    Existing ``run_agent_sync`` reuses the latest active conversation for the
    same agent + session when ``conversation_id`` is omitted. That behavior is
    useful for simple integrations but ambiguous for ChatGPT-style UIs where a
    logged-in user can create and switch between multiple chats.

    Set ``create_new=true`` to force a fresh Agent Conversation, then run the
    first message inside that new conversation. Subsequent turns should pass the
    returned ``conversation_id``.

    Runs are queue-first by default; pass ``now=true`` to force direct
    execution in the request (see ``run_agent_sync``).

    ``allow_guest=True`` is intentional (Track-Item: ST-R4.3), mirroring
    ``run_agent_sync``. This function re-implements the same oracle-avoidance
    check inline in its ``create_new`` branch (a nonexistent ``agent_name``
    and an existing ``allow_guest=0`` agent must throw an identical
    ``frappe.PermissionError`` to a Guest caller) rather than delegating to
    ``run_agent_sync`` for that check — note the drift risk already flagged
    in the CURRENT_STATE audit (archived in the workspace) ("`n` (guest-facing) duplicates
    guest/capability/access checks from `run_agent_sync` rather than
    delegating"). When ``create_new`` is falsy, this function skips its own
    check entirely and delegates straight to ``run_agent_sync``, which
    performs the identical check itself — so the invariant still holds
    end-to-end, but only because both copies are kept in sync by hand. The
    ``@compat_rate_limit`` decorator above (keyed by user on Frappe v16, IP-only
    on v15 where ``user_based`` is unavailable) is applied directly to this entrypoint
    (rather than relying solely on the one inside ``run_agent_sync``)
    because the ``create_new=True`` branch does real work (creating a new
    Agent Conversation) before ever calling ``run_agent_sync``, so gating
    only the inner call would let a flooding Guest caller spam conversation
    creation without ever tripping the limiter.
    """
    from huf.ai.agent.agent_form_api import reject_reserved_run_markers
    reject_reserved_run_markers(run_kind, channel_id)

    if not agent_name:
        frappe.throw(_("Agent Name is required"))

    if not channel_id:
        channel_id = "api"

    # Chat endpoint: the agent must be chat-enabled, as on the SSE path. Missing and
    # guest-denied agents are rejected first so the error is not an enumeration oracle.
    try:
        chat_agent_doc = frappe.get_doc("Agent", agent_name)
    except frappe.DoesNotExistError:
        chat_agent_doc = None
    if chat_agent_doc is not None and not (frappe.session.user == "Guest" and not chat_agent_doc.allow_guest):
        assert_agent_access(chat_agent_doc, user=frappe.session.user)
        assert_agent_allows_chat(chat_agent_doc)

    if _as_bool(create_new):
        try:
            agent_doc = frappe.get_doc("Agent", agent_name)
        except frappe.DoesNotExistError:
            agent_doc = None
        if agent_doc is None or (frappe.session.user == "Guest" and not agent_doc.allow_guest):
            frappe.throw(_("Agent not found or access denied."), frappe.PermissionError)

        assert_agent_access(agent_doc, user=frappe.session.user)

        if frappe.session.user != "Guest" and not has_agent_run_capability(frappe.session.user, agent_doc):
            frappe.throw(_("You are not authorized to use this agent."), frappe.PermissionError)

        guest_run.mark_guest_run(agent_name)
        conv_manager = ConversationManager(
            agent_name=agent_name,
            channel=channel_id,
            external_id=external_id,
        )
        conversation = conv_manager.create_new_conversation(
            title=f"Chat with {agent_name}",
            project=project,
        )
        conversation_id = conversation.name

    return run_agent_sync(
        agent_name=agent_name,
        prompt=prompt,
        provider=provider,
        model=model,
        channel_id=channel_id,
        external_id=external_id,
        conversation_id=conversation_id,
        parent_run_id=parent_run_id,
        orchestration_id=orchestration_id,
        response_format=response_format,
        flow_run_id=flow_run_id,
        flow_node_id=flow_node_id,
        run_kind=run_kind,
        prompt_template=prompt_template,
        prompt_version=prompt_version,
        parent_conversation_id=parent_conversation_id,
        invoked_by_agent=invoked_by_agent,
        prompt_cache_options=prompt_cache_options,
        now=now,
        project=project,
    )
