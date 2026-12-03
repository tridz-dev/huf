# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Cross-import duplicate check: the same content added again to the same source.

Each upload gets a new File document, so the external key differs and the key
rule alone cannot see the repeat. The content checksum can. Only rows that are
live (waiting, running or indexed) count; a failed or skipped row is not a copy.
"""

from __future__ import annotations

import frappe

LIVE_STATUSES = ("Pending", "Processing", "Indexed")


def already_added(source_name: str, checksum: str | None) -> bool:
	"""True when this source already holds an input with the same content checksum."""
	if not checksum:
		return False
	return bool(
		frappe.db.exists(
			"Knowledge Input",
			{"knowledge_source": source_name, "external_checksum": checksum, "status": ("in", LIVE_STATUSES)},
		)
	)
