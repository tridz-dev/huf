"""Re-index a Knowledge Input when the user edits what it indexes."""

import frappe

# Fields whose value is embedded or labels the stored chunks. The title is
# stored in every chunk's metadata (source_title), so a rename re-indexes too.
CONTENT_FIELDS = ("text", "url", "file", "title", "input_type")


def content_changed(doc) -> bool:
	if doc.is_new():
		return False
	before = doc.get_doc_before_save()
	if before is None:
		return False
	return any(before.get(f) != doc.get(f) for f in CONTENT_FIELDS)


def mark_updating(doc) -> None:
	"""Called from validate: flag the edit as pending so the list shows progress."""
	if content_changed(doc):
		doc.status = "Pending"
		doc.error_message = None
		doc.flags.huf_reindex = True


def queue_if_edited(doc) -> None:
	"""Called from on_update: queue once; worker status writes never re-enter."""
	if not doc.flags.get("huf_reindex"):
		return
	doc.flags.huf_reindex = False
	if getattr(frappe.flags, "huf_bulk_ingestion", False):
		return
	doc.queue_processing()  # job_id + deduplicate collapse bulk edits
