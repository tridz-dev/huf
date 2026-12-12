"""Re-index a Knowledge Input when the user edits what it indexes."""

import frappe
from frappe.utils.background_jobs import get_job_status
from huf.ai.runtime.queues import KIND_KNOWLEDGE, enqueue_job
from rq.job import JobStatus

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
	if mark_rerun_if_running(doc):
		return  # enqueue(deduplicate) would drop it; the running job re-queues on completion
	doc.queue_processing()  # job_id + deduplicate collapse bulk edits


# --- edits that land while the processing job is running -------------------

MAX_RERUNS = 3
FLAG_TTL = 6 * 60 * 60


def _flag_key(name):
	return f"knowledge_input_rerun:{name}"


def _count_key(name):
	return f"knowledge_input_reruns:{name}"


def _job_id(name, n=0):
	return f"process_input_{name}" if n == 0 else f"process_input_{name}_rerun{n}"


def mark_rerun_if_running(doc) -> bool:
	"""True when a processing job for it is queued or running; flag it only if running.

	A queued job has not read the doc yet, so it indexes the edit itself.
	"""
	statuses = {get_job_status(_job_id(doc.name, n)) for n in range(MAX_RERUNS + 1)}
	if JobStatus.STARTED in statuses:
		frappe.cache().set_value(_flag_key(doc.name), 1, expires_in_sec=FLAG_TTL)
		return True
	return JobStatus.QUEUED in statuses


def is_edit_conflict(exc) -> bool:
	"""The worker saved a stale doc because the user edited it meanwhile."""
	return isinstance(exc, frappe.TimestampMismatchError)


def save_final_status(doc, values: dict) -> None:
	"""Write worker results straight to the DB so a concurrent edit cannot clash."""
	frappe.db.set_value("Knowledge Input", doc.name, values, update_modified=False)
	doc.update(values)


NO_TEXT_HINT = (
	"No text could be extracted. For scanned PDFs or images add an OCR (extract_ocr) "
	"or vision (extract_vision) stage to this source's pipeline."
)


def save_indexed(doc, chunks_added, character_count, processed_at, extra=None) -> None:
	if not chunks_added:
		# Honesty rule: an input that wrote nothing is Skipped / No Text, never Indexed with 0 chunks.
		save_final_status(
			doc,
			{**(extra or {}),
				"status": "Skipped",
				"skip_reason": "No Text",
				"chunks_created": 0,
				"character_count": character_count or 0,
				"processed_at": processed_at,
				"error_message": NO_TEXT_HINT,
			},
		)
		return
	save_final_status(
		doc,
		{**(extra or {}),
			"status": "Indexed",
			"skip_reason": None,
			"chunks_created": chunks_added,
			"character_count": character_count,
			"processed_at": processed_at,
			"error_message": None,
		},
	)


def finish_or_rerun(name) -> bool:
	"""After the final write: re-index once more if the input was edited meanwhile."""
	cache = frappe.cache()
	if not cache.get_value(_flag_key(name)):
		cache.delete_value(_count_key(name))
		return False
	cache.delete_value(_flag_key(name))  # clear first: no loops
	n = (cache.get_value(_count_key(name)) or 0) + 1
	if n > MAX_RERUNS:
		cache.delete_value(_count_key(name))
		frappe.db.set_value(
			"Knowledge Input", name,
			{"status": "Error", "error_message": "Edited repeatedly while indexing; please Reprocess"},
			update_modified=False,
		)
		frappe.db.commit()
		return False
	cache.set_value(_count_key(name), n, expires_in_sec=FLAG_TTL)
	frappe.db.set_value(
		"Knowledge Input", name, {"status": "Pending", "error_message": None}, update_modified=False
	)
	frappe.db.commit()
	from huf.ai.knowledge.indexer import process_single_input

	enqueue_job(
		KIND_KNOWLEDGE,
		process_single_input,
		knowledge_input=name,
		job_id=_job_id(name, n),  # the running job still owns the base id
		deduplicate=True,
		enqueue_after_commit=True,
	)
	return True


def handle_edit_conflict(doc) -> None:
	"""Edited while indexing: no Error on input or source; index the new content."""
	frappe.db.rollback()
	frappe.cache().set_value(_flag_key(doc.name), 1, expires_in_sec=FLAG_TTL)
	finish_or_rerun(doc.name)
