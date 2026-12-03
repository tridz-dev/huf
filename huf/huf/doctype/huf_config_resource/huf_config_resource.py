# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Huf Config Resource: ledger of resources applied via declarative config.

One row per `(kind, metadata.name)` recording the content hash last applied.
"""

from frappe.model.document import Document


class HufConfigResource(Document):
	pass
