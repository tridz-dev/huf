"""A short, user-facing note about how a Knowledge Source searches (stored in ``search_note``)."""

import frappe

EXACT_SCAN_NOTE = (
	"Large embeddings ({dim}): search uses exact scan, which is slower on big sources. "
	"Set a smaller Embedding size to get a faster index."
)


def exact_scan_note(dimension: int) -> str:
	return EXACT_SCAN_NOTE.format(dim=dimension)


def set_search_note(source: str | None, note: str | None) -> None:
	"""Persist the note when it changed. Never raises: a note must not break indexing or search."""
	if not source:
		return
	try:
		if not frappe.db.exists("Knowledge Source", source):
			return
		if (frappe.db.get_value("Knowledge Source", source, "search_note") or None) == (note or None):
			return
		frappe.db.set_value("Knowledge Source", source, "search_note", note or "", update_modified=False)
	except Exception as exc:  # noqa: BLE001
		frappe.logger().warning(f"search_note update failed for {source}: {exc!s}")
