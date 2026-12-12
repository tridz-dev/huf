"""Draft-test record cleanup: delete a throwaway draft run/conversation and its child rows."""

import frappe

DRAFT_CHANNEL = "draft_test"


def _discard_draft_records(run_name=None, conversation_name=None):
    """Draft tests are throwaway: remove their run, tool calls, messages and conversation so they
    never show in conversation lists, analytics or run budgets.

    Tolerates a missing run (crash before insert). The conversation and its messages are only
    deleted when the conversation's channel is "draft_test", so a bad run->conversation link can
    never take a real conversation with it.

    Rows keyed by the run/conversation are removed explicitly (db.delete skips link cleanup):
    tool calls, messages, context artifacts, memory records, pins, chat rows, rollup archive
    rows, and Comment/Version entries. Analytics rollups are keyed by dimension buckets, not by
    run, and draft runs are excluded from them (run_kind != draft_test), so none remain.
    """
    if run_name:
        _delete_pending_confirmations({"agent_run": run_name})
        _delete_rows("Agent Tool Call", {"agent_run": run_name})
        _delete_rows("Agent Message", {"agent_run": run_name})
        _delete_rows("Agent Context Artifact", {"agent_run": run_name})
        _delete_rows("Memory Record", {"run": run_name})
        _delete_rows("Comment", {"reference_doctype": "Agent Run", "reference_name": run_name})
        _delete_rows("Version", {"ref_doctype": "Agent Run", "docname": run_name})
        _delete_rows("Agent Run", {"name": run_name})
    if conversation_name and frappe.db.get_value("Agent Conversation", conversation_name, "channel") == DRAFT_CHANNEL:
        _delete_pending_confirmations({"conversation": conversation_name})
        run_names = frappe.get_all("Agent Run", filters={"conversation": conversation_name}, pluck="name")
        if run_names:
            _delete_rows("Agent Tool Call", {"agent_run": ["in", run_names]})
        for dt in ("Agent Message", "Agent Context Artifact", "Memory Record", "Conversation Pin",
                   "Agent Chat", "Agent Run Analytics Rollup Archive"):
            _delete_rows(dt, {"conversation": conversation_name})
        _delete_rows("Agent Run", {"conversation": conversation_name})
        _delete_rows("Comment", {"reference_doctype": "Agent Conversation", "reference_name": conversation_name})
        _delete_rows("Version", {"ref_doctype": "Agent Conversation", "docname": conversation_name})
        _delete_rows("Agent Conversation", {"name": conversation_name})


def _delete_rows(doctype, filters):
    """Delete matching rows child-first, in name order, so concurrent discards lock in a stable order."""
    names = sorted(frappe.get_all(doctype, filters=filters, pluck="name", limit_page_length=0) or [])
    if names:
        frappe.db.delete(doctype, {"name": ["in", names]})


def _delete_pending_confirmations(filters):
    """A draft run is discarded, so approvals parked by it can never be acted on: remove them."""
    _delete_rows("Agent Tool Confirmation", {**filters, "state": "pending"})
