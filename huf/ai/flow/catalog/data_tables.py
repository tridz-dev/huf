"""Data Tables as flow trigger sources.

A Data Table is a DocType in the ``Huf`` module (Huf's own bookkeeping is never a trigger source), but it
holds the user's records: a record rule or a relative schedule on it must fire like on any other document.
"""

from __future__ import annotations

import frappe


def is_data_table_doctype(doctype: str) -> bool:
	"""True for the DocType behind a user-made Data Table (registered in ``Huf Data Table``)."""
	return bool(doctype) and bool(frappe.db.exists("Huf Data Table", {"doctype_name": doctype}))


def trigger_doctype_rows(readable: list[str], filters: dict) -> list[dict]:
	"""DocType rows ``{name, module, custom}`` of the readable Data Tables, for the trigger picker."""
	tables = frappe.get_all("Huf Data Table", pluck="doctype_name", limit_page_length=0, ignore_permissions=True)
	tables = [t for t in tables if t in readable]
	if not tables:
		return []
	return frappe.get_all(
		"DocType",
		filters={"name": ("in", tables), **filters},
		fields=["name", "module", "custom"],
		limit_page_length=0,
		ignore_permissions=True,
	)
