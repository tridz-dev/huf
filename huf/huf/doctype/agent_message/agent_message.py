# Copyright (c) 2025, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class AgentMessage(Document):
	pass


def on_doctype_update():
	"""Unique (conversation, conversation_index). Fresh installs skip patches, so create it here. Rows
	that already collide are renumbered first, the same repair the patch applies."""
	from huf.patches.v1.add_agent_message_conversation_index_unique import _UNIQ_NAME, _repair_duplicates
	from huf.db_indexes import ensure_index, index_exists

	if not index_exists("Agent Message", _UNIQ_NAME):
		_repair_duplicates()
	ensure_index("Agent Message", ["conversation", "conversation_index"], _UNIQ_NAME, unique=True)
