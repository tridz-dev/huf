"""Conversation purge helpers (trash retention and hard delete)."""

from __future__ import annotations

import frappe

DEFAULT_TRASH_RETENTION_DAYS = 30  # matches Agent.trash_retention_days default

# Ordered escalation of destructive actions a retention policy may permit.
_RETENTION_POLICY_ORDER = ("allow_hide", "allow_archive", "allow_trash", "allow_delete")

# Minimum retention policy required to move a conversation into each status.
_STATUS_REQUIRED_POLICY = {
    "Hidden": "allow_hide",
    "Archived": "allow_archive",
    "Trashed": "allow_trash",
}


def _policy_permits(policy: str, required: str) -> bool:
    """Check whether `policy` is at least as permissive as `required` on the escalation ladder."""
    if not policy or policy not in _RETENTION_POLICY_ORDER:
        return False
    return _RETENTION_POLICY_ORDER.index(policy) >= _RETENTION_POLICY_ORDER.index(required)


def _effective_policy(policy: str | None) -> str:
    """Doctype Select default only applies to new docs — rows created before this policy
    field existed have no value in the DB. Treat missing/unrecognized policy as the same
    'allow_trash' default declared on the Agent doctype, rather than silently denying every
    lifecycle action for pre-existing agents."""
    if policy in _RETENTION_POLICY_ORDER:
        return policy
    return "allow_trash"


def orphan_conversation_links(conversation: str):
    """Clear every Link field across the schema that points at this Agent Conversation,
    instead of deleting the referencing records — preserves Agent Message/Agent Run/etc.
    as an audit trail and avoids frappe.exceptions.LinkExistsError on delete_doc."""
    link_fields = frappe.get_all(
        "DocField",
        filters={"fieldtype": "Link", "options": "Agent Conversation"},
        fields=["parent as doctype", "fieldname"],
    )
    link_fields += frappe.get_all(
        "Custom Field",
        filters={"fieldtype": "Link", "options": "Agent Conversation"},
        fields=["dt as doctype", "fieldname"],
    )
    for link in link_fields:
        if link.doctype == "Agent Conversation":
            continue
        if link.doctype == "Agent Context Artifact":
            # T-11b (F-16): artifacts get a real cascade -- delete, not orphan --
            # via AgentConversation.on_trash -> context_artifacts.delete_conversation_artifacts.
            # That cascade runs inside frappe.delete_doc's on_trash step, which is *after*
            # this function (called by hard_delete_conversation before delete_doc), so it
            # must still see this conversation's artifacts; nulling the link here first
            # would silently orphan them instead.
            continue
        meta = frappe.get_meta(link.doctype)
        if meta.istable:
            # Child tables are deleted along with their parent document; nothing to orphan.
            continue
        record_names = frappe.get_all(link.doctype, filters={link.fieldname: conversation}, pluck="name")
        for record_name in record_names:
            frappe.db.set_value(link.doctype, record_name, link.fieldname, None, update_modified=False)


def purge_conversation(conversation: str):
    """Delete a conversation and clear links to it, keeping the Agent Message/Agent Run audit trail.

    No policy or owner checks here: callers decide. The user-facing endpoint requires
    ``allow_delete``; the scheduler purge acts on the agent's own trash retention window.
    """
    orphan_conversation_links(conversation)

    frappe.delete_doc("Agent Conversation", conversation, ignore_permissions=True)
    frappe.db.commit()

    return {"status": "ok", "deleted": conversation}


AUTO_ARCHIVE_BATCH_SIZE = 500


def auto_archive_inactive_conversations(batch_size: int = AUTO_ARCHIVE_BATCH_SIZE):
    """Scheduler entry point: archive Active conversations idle longer than the agent's ``auto_archive_after_days``.

    Only agents with ``auto_archive_after_days > 0`` whose retention policy permits archiving are
    touched. Works in batches and commits after each one; nothing is deleted.
    """
    agents = frappe.get_all(
        "Agent",
        filters={"auto_archive_after_days": [">", 0]},
        fields=["name", "auto_archive_after_days", "conversation_retention_policy"],
    )
    archived = 0
    for agent in agents:
        if not _policy_permits(_effective_policy(agent.conversation_retention_policy), "allow_archive"):
            continue
        try:
            now = frappe.utils.now_datetime()
            cutoff = frappe.utils.add_days(now, -int(agent.auto_archive_after_days))
            while True:
                names = frappe.get_all(
                    "Agent Conversation",
                    filters={"agent": agent.name, "status": "Active", "last_activity": ["<", cutoff]},
                    pluck="name",
                    limit_page_length=batch_size,
                )
                if not names:
                    break
                frappe.db.set_value(
                    "Agent Conversation",
                    {"name": ["in", names]},
                    {"status": "Archived", "archived_at": now},
                    update_modified=False,
                )
                frappe.db.commit()
                archived += len(names)
                if len(names) < batch_size:
                    break
        except Exception:  # boundary exception handler: scheduler job
            frappe.db.rollback()
            frappe.log_error(
                message=f"auto_archive_inactive_conversations error for {agent.name}: {frappe.get_traceback()}",
                title="Huf Scheduler",
            )
    return archived
