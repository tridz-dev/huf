# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class KnowledgeRetrievalLog(Document):
	"""One row per agent knowledge search (written by retriever._knowledge_search)."""

	pass
