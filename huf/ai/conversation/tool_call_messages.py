"""Tool-call message helpers: persist a tool result into its Agent Message and re-sync tool status.

Split out of ``huf.ai.conversation_manager`` (which re-exports both names) to keep that module small.
"""

import json
from typing import Any

import frappe
from frappe import _

from huf.ai import guest_run


def update_tool_call_message(
    message_name: str,
    tool_call_id: str,
    tool_call: dict | list,
    result_content: Any,
    agent_doc=None,
    status: str = "Completed",
) -> bool:
    """
    Update an existing 'Tool Call' Agent Message with a bounded result envelope.

    The raw tool result is persisted through the Result Store (``Agent
    Execution Result``).  The Agent Message receives only a bounded envelope
    and a reference, so large payloads do not enter model context.

    Args:
        message_name: Name of the Agent Message to update.
        tool_call_id: LLM-generated tool call id.
        tool_call: Tool call payload (dict or list) to persist in tool_calls.
        result_content: Raw result returned by the tool.
        agent_doc: Agent DocType (used for max_context_chars threshold).
        status: Execution status for the result record ("Completed" or "Failed").

    Returns:
        True if the message was updated, False otherwise.
    """
    if not message_name:
        return False

    try:
        msg_doc = frappe.get_doc("Agent Message", message_name)
    except (frappe.DoesNotExistError, frappe.DataError) as e:
        frappe.log_error(
            title="Tool Call Message Update",
            message=f"Could not load Agent Message '{message_name}' for tool result update: {e}",
        )
        return False

    try:
        from huf.ai.results import policy as result_policy
        from huf.ai.results.store import persist_result

        # Resolve run/conversation/tool_call links from the message.
        run_name = msg_doc.agent_run
        conversation_name = msg_doc.conversation
        tool_call_link = msg_doc.tool_call
        source_tool = None
        if tool_call_link:
            source_tool = frappe.db.get_value("Agent Tool Call", tool_call_link, "tool")

        if not run_name or not conversation_name or not tool_call_link:
            # Fall back to legacy behavior if lineage is missing.
            return _legacy_update_tool_call_message(
                msg_doc, tool_call_id, tool_call, result_content, agent_doc
            )

        result_status = status if status in ("Completed", "Failed") else "Completed"

        result_doc, envelope = persist_result(
            result_content=result_content,
            run=run_name,
            tool_call=tool_call_link,
            conversation=conversation_name,
            source_tool=source_tool,
            visibility="model_visible",
            agent_doc=agent_doc,
            status=result_status,
        )

        size_bytes = result_doc.size_bytes or 0
        use_reference = size_bytes > result_policy.INLINE_THRESHOLD_BYTES

        envelope_text = json.dumps(envelope, default=str)
        msg_doc.content = envelope_text
        msg_doc.kind = "Tool Result"
        msg_doc.record_kind = "result_snapshot"
        msg_doc.context_policy = "include_reference" if use_reference else "include_full"
        msg_doc.context_summary = result_doc.summary or envelope.get("summary", "")
        msg_doc.reference_doctype = "Agent Execution Result"
        msg_doc.reference_name = result_doc.name
        msg_doc.tool_call_id = tool_call_id
        if tool_call is not None:
            msg_doc.tool_calls = (
                json.dumps(tool_call, default=str)
                if not isinstance(tool_call, str)
                else tool_call
            )

        # Only users who can write Agent Messages should be able to mutate a
        # persisted tool-call row. Standard permissions cover authenticated
        # Huf users; system callers must run as a user with this permission.
        if not guest_run.may("Agent Message", "write", doc=msg_doc):
            frappe.throw(
                _("Not permitted to update Agent Message {0}").format(msg_doc.name),
                frappe.PermissionError,
            )
        guest_run.allow_write(msg_doc).save()
        return True
    except Exception as e:
        frappe.log_error(
            title="Tool Call Message Update",
            message=f"Error updating tool call message '{message_name}': {e}",
        )
        return False


def _legacy_update_tool_call_message(
    msg_doc,
    tool_call_id: str,
    tool_call: dict | list,
    result_content: Any,
    agent_doc=None,
) -> bool:
    """Legacy fallback used when result-store lineage is unavailable."""
    if isinstance(result_content, str):
        result_str = result_content
    else:
        result_str = json.dumps(result_content, default=str)

    result_summary = (result_str[:200] + "...") if len(result_str) > 200 else result_str

    max_context_chars = 2000
    if agent_doc:
        try:
            max_context_chars = int(getattr(agent_doc, "max_context_chars", 2000) or 2000)
        except (ValueError, TypeError):
            max_context_chars = 2000
    max_context_chars = max(max_context_chars, 500)

    use_reference = len(result_str) > max_context_chars

    existing_content = msg_doc.content or ""
    if "**Tool Result:**" not in existing_content:
        msg_doc.content = existing_content + f"\n\n**Tool Result:**\n{result_str}"

    msg_doc.kind = "Tool Result"
    msg_doc.record_kind = "tool_result"
    msg_doc.context_policy = "include_reference" if use_reference else "include_full"
    msg_doc.context_summary = result_summary
    msg_doc.reference_doctype = "Agent Tool Call"
    if msg_doc.tool_call:
        msg_doc.reference_name = msg_doc.tool_call
    msg_doc.tool_call_id = tool_call_id
    if tool_call is not None:
        msg_doc.tool_calls = (
            json.dumps(tool_call, default=str)
            if not isinstance(tool_call, str)
            else tool_call
        )

    if not guest_run.may("Agent Message", "write", doc=msg_doc):
        frappe.throw(
            _("Not permitted to update Agent Message {0}").format(msg_doc.name),
            frappe.PermissionError,
        )
    guest_run.allow_write(msg_doc).save()
    return True


def sync_tool_status_to_message(tool_call_name: str | None) -> None:
    """Re-sync fetch_from tool fields from ``Agent Tool Call`` to its ``Agent Message``.

    ``tool_name``, ``tool_args`` and ``tool_status`` on ``Agent Message`` are
    ``fetch_from`` copies of the linked ``Agent Tool Call``. They are refreshed
    only when the message is saved, so sync-fallback rows can keep stale values
    (e.g. ``tool_status="Queued"``) after the tool call completes. This helper
    forces the re-sync explicitly.
    """
    if not tool_call_name:
        return

    message_name = frappe.db.get_value("Agent Message", {"tool_call": tool_call_name}, "name")
    if not message_name:
        return

    try:
        tc_doc = frappe.get_doc("Agent Tool Call", tool_call_name)
        msg_doc = frappe.get_doc("Agent Message", message_name)
        msg_doc.tool_status = tc_doc.status
        msg_doc.tool_name = tc_doc.tool
        msg_doc.tool_args = tc_doc.tool_args
        msg_doc.save(ignore_permissions=True)
    except Exception as e:
        frappe.log_error(
            f"Error syncing tool status from {tool_call_name} to message {message_name}: {e}",
            "Tool Status Sync"
        )
