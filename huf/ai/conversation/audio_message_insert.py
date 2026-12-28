"""Insert the Agent Message for an audio upload with a collision-safe ``conversation_index`` (MA-11)."""

import frappe
from frappe import _

_MAX_ATTEMPTS = 3


def insert_audio_user_message(
    *, conversation_id, transcript, agent_name, agent_doc, agent_run_id, stt_model_link, message_status, file_doc,
    session_id=None,
):
    """Create the user Audio message; retry when a concurrent insert took the same index.

    Returns ``(message_doc, conversation_index)``.
    """
    for attempt in range(_MAX_ATTEMPTS):
        # Lock the conversation row so concurrent appenders serialise on the MAX read.
        frappe.db.get_value("Agent Conversation", conversation_id, "name", for_update=True)
        last_index = frappe.db.sql(
            """
            SELECT MAX(conversation_index) as last_index
            FROM `tabAgent Message`
            WHERE conversation = %s
            """,
            (conversation_id,),
            as_dict=1,
        )
        conversation_index = (
            last_index[0].last_index if last_index and last_index[0].last_index is not None else 0
        ) + 1

        message_doc = frappe.get_doc({
            "doctype": "Agent Message",
            "conversation": conversation_id,
            "role": "user",
            "content": transcript,
            "kind": "Audio",
            "agent": agent_name,
            "provider": agent_doc.provider if agent_doc else None,
            "model": agent_doc.model if agent_doc else None,
            "agent_run": agent_run_id,
            "conversation_index": conversation_index,
            "is_agent_message": 0,
            "user": frappe.session.user,
        })
        if session_id:
            message_doc.session_id = session_id
        if stt_model_link:
            message_doc.stt_model = stt_model_link
        if message_status:
            message_doc.status = message_status
        if file_doc and file_doc.file_url:
            message_doc.voice_message = file_doc.file_url
        # Audio user messages are created during agent/chat execution. Authenticated users need Agent
        # Message create permission; Guest agents rely on the system-level bypass.
        try:
            if frappe.session.user == "Guest":
                message_doc.insert(ignore_permissions=True)
            else:
                if not frappe.has_permission("Agent Message", "create", doc=message_doc):
                    frappe.throw(_("Not permitted to create Agent Message"), frappe.PermissionError)
                message_doc.insert()
            return message_doc, conversation_index
        except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
            if attempt == _MAX_ATTEMPTS - 1:
                raise
