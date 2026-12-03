"""Persistence for the Knowledge Parent Chunk store (Parent-Child chunking)."""

from __future__ import annotations

import frappe
from frappe.utils import now_datetime

from ..chunkers.hierarchical import MAX_PARENT_TEXT_CHARS
from ..pages import page_for_offset

DOCTYPE = "Knowledge Parent Chunk"
_FIELDS = [
	"name", "creation", "modified", "modified_by", "owner", "docstatus", "idx",
	"knowledge_source", "knowledge_input", "parent_id", "parent_index",
	"char_start", "char_end", "page_start", "page_end", "text",
]  # fmt: skip
BATCH = 500


def parent_rows(parents, page_offsets=None) -> list[dict]:
	"""Plain row dicts for ``write_parents`` (pure; computes page refs)."""
	rows = []
	for p in parents:
		page_start = page_end = None
		if page_offsets:
			page_start = page_for_offset(page_offsets, p.char_start)
			page_end = page_for_offset(page_offsets, max(p.char_end - 1, p.char_start))
		rows.append(
			{
				"parent_id": p.parent_id,
				"parent_index": p.parent_index,
				"char_start": p.char_start,
				"char_end": p.char_end,
				"page_start": page_start,
				"page_end": page_end,
				"text": (p.text or "")[:MAX_PARENT_TEXT_CHARS],
			}
		)
	return rows


def write_parents(knowledge_source: str, knowledge_input: str, rows: list[dict]) -> int:
	"""Replace the parents of one input with ``rows`` (bulk insert)."""
	delete_parents_for_input(knowledge_input)
	if not rows:
		return 0
	now = now_datetime()
	user = frappe.session.user
	for i in range(0, len(rows), BATCH):
		values = [
			(
				r["parent_id"], now, now, user, user, 0, 0,
				knowledge_source, knowledge_input, r["parent_id"], r["parent_index"],
				r["char_start"], r["char_end"], r.get("page_start"), r.get("page_end"), r["text"],
			)
			for r in rows[i : i + BATCH]
		]  # fmt: skip
		frappe.db.bulk_insert(DOCTYPE, _FIELDS, values, ignore_duplicates=True)
	return len(rows)


def delete_parents_for_input(knowledge_input: str) -> None:
	frappe.db.delete(DOCTYPE, {"knowledge_input": knowledge_input})


def delete_parents_for_source(knowledge_source: str) -> None:
	frappe.db.delete(DOCTYPE, {"knowledge_source": knowledge_source})
