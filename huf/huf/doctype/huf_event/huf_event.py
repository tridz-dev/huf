# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Huf Event: one row per thin event in the append-only outbox (see ``huf.ai.events``).

Rows are written only by ``huf.ai.events.emit`` and never edited; ``name`` is a database-assigned, increasing integer that
the feed and the stream use as the cursor.
"""

from frappe.model.document import Document


class HufEvent(Document):
	pass
