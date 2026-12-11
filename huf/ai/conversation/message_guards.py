"""Guards for the public ``add_message`` API (MA-12)."""

import frappe
from frappe import _

from huf.permissions import SYSTEM_MANAGER, has_capability

PUBLIC_MESSAGE_ROLES = ("user", "tool", "system")


def require_public_message_role(role: str) -> None:
    """``agent`` messages are written by the runtime through ConversationManager, never by the public API."""
    if role not in PUBLIC_MESSAGE_ROLES:
        frappe.throw(
            _("Role '{0}' is not allowed via the public add_message API.").format(role),
            frappe.PermissionError,
        )


def require_conversation_writer(conv_doc) -> None:
    """Block cross-conversation injection: owner, System Manager or ``chat.view_all`` only."""
    user = frappe.session.user
    if conv_doc.owner == user or SYSTEM_MANAGER in frappe.get_roles() or has_capability(user, "chat.view_all"):
        return
    frappe.throw(_("Not permitted to add messages to this conversation."), frappe.PermissionError)
