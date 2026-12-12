# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""Permission helpers for ``Agent Execution Result``.

Role permissions mirror ``Agent Tool Call`` (System Manager all; Huf Manager
and Huf User create/read/write).  This module adds conversation ownership and
participant scoping on top of those role permissions.
"""

import frappe
from frappe import _


def _is_conversation_participant(conversation_name: str, user: str | None = None) -> bool:
    """Return True if ``user`` (default: current user) owns or participates in the conversation."""
    if not conversation_name:
        return False

    user = user or frappe.session.user
    if user == "Administrator":
        return True

    conv = frappe.db.get_value(
        "Agent Conversation",
        conversation_name,
        ["owner", "session_id"],
        as_dict=True,
    )
    if not conv:
        return False

    if conv.owner == user:
        return True

    # Anyone who has already written an Agent Message in this conversation is a
    # participant.  This covers assistant/tool messages as well as multi-user
    # conversations.
    participant = frappe.db.exists(
        "Agent Message",
        {"conversation": conversation_name, "owner": user},
    )
    if participant:
        return True

    return False


def can_read_result(result_doc) -> bool:
    """Return True if the current user may read ``result_doc``."""
    if not result_doc:
        return False

    if frappe.has_permission("Agent Execution Result", "read", doc=result_doc):
        return True

    # Role permission denied; still allow conversation participants to read
    # results attached to their own conversations.
    return _is_conversation_participant(result_doc.conversation)


def can_write_result(result_doc) -> bool:
    """Return True if the current user may write ``result_doc``."""
    if not result_doc:
        return False

    if frappe.has_permission("Agent Execution Result", "write", doc=result_doc):
        return True

    return _is_conversation_participant(result_doc.conversation)


def require_result_read_permission(result_doc):
    """Throw ``PermissionError`` if the current user cannot read the result."""
    if not can_read_result(result_doc):
        frappe.throw(
            _("Not permitted to read Agent Execution Result {0}").format(result_doc.name),
            frappe.PermissionError,
        )


def require_result_write_permission(result_doc):
    """Throw ``PermissionError`` if the current user cannot write the result."""
    if not can_write_result(result_doc):
        frappe.throw(
            _("Not permitted to write Agent Execution Result {0}").format(result_doc.name),
            frappe.PermissionError,
        )


def _is_unrestricted(user: str) -> bool:
    return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def has_permission(doc, ptype=None, user=None):
    """Frappe ``has_permission`` hook for ``Agent Execution Result``.

    Role permissions still apply; this hook only denies. Outside System Manager, a user may
    touch a result only when they own it or take part in the conversation it belongs to.
    """
    user = user or frappe.session.user
    if _is_unrestricted(user) or doc.get("owner") == user:
        return True
    return _is_conversation_participant(doc.get("conversation"), user)


def get_permission_query_conditions(user=None):
    """List-view/report filter matching :func:`has_permission`."""
    user = user or frappe.session.user
    if _is_unrestricted(user):
        return ""
    quoted = frappe.db.escape(user)
    table = "`tabAgent Execution Result`"
    return (
        f"({table}.owner = {quoted} or {table}.conversation in ("
        f"select name from `tabAgent Conversation` where owner = {quoted}) or {table}.conversation in ("
        f"select distinct conversation from `tabAgent Message` where owner = {quoted}))"
    )
