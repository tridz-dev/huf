"""Ingestion records and scheduled re-crawl for Web page and Text inputs (RAG UX P2-4).

Uploads and storage imports run through a Knowledge Ingestion header. Web page and
Text inputs are indexed one at a time and used to leave no record, so a failed
re-crawl left nothing to look at. Each run now writes a finished header (kind URL
or Text) and links the input to it. The header is written after the run, never
active, so it cannot block an upload to the same source.
"""

from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.utils import now_datetime
from huf.ai.runtime.queues import KIND_KNOWLEDGE, enqueue_job

DIRECT_KINDS = {"URL": "URL", "Text": "Text"}
RESYNC_INTERVALS = {"Daily": timedelta(hours=23), "Weekly": timedelta(days=7) - timedelta(hours=1)}
MAX_RESYNC_PER_RUN = 100


def ingestion_status_for(result: dict) -> tuple[str, str | None]:
	"""Map an indexer result to the header's terminal status and error message."""
	if result.get("status") == "error":
		from huf.ai.knowledge.ingestion.stored_reason import plain_reason

		raw = str(result.get("error") or "")
		return "Failed", (plain_reason(Exception(raw)) if raw else None)
	return "Completed", None


def should_record(input_type: str | None, current_ingestion_kind: str | None, has_ingestion: bool) -> bool:
	"""Web/Text inputs get a record; inputs owned by a bulk import keep theirs."""
	if input_type not in DIRECT_KINDS:
		return False
	return not has_ingestion or current_ingestion_kind in DIRECT_KINDS.values()


def record_direct_ingestion(
	knowledge_input: str, result: dict, started_at: datetime | None = None
) -> str | None:
	"""Write the finished Knowledge Ingestion header for one Web/Text run. Returns its name."""
	row = frappe.db.get_value(
		"Knowledge Input",
		knowledge_input,
		["input_type", "knowledge_source", "ingestion", "chunks_created"],
		as_dict=True,
	)
	if not row:
		return None
	kind = frappe.db.get_value("Knowledge Ingestion", row.ingestion, "source_kind") if row.ingestion else None
	if not should_record(row.input_type, kind, bool(row.ingestion)):
		return None
	status, error = ingestion_status_for(result)
	finished = now_datetime()
	header = frappe.get_doc(
		{
			"doctype": "Knowledge Ingestion",
			"knowledge_source": row.knowledge_source,
			"status": status,
			"source_kind": DIRECT_KINDS[row.input_type],
			"total_items": 1,
			"started_at": started_at or finished,
			"finished_at": finished,
			"error_message": error,
		}
	).insert(ignore_permissions=True)
	frappe.db.set_value("Knowledge Input", knowledge_input, "ingestion", header.name, update_modified=False)
	frappe.db.commit()
	return header.name


def mark_no_text(knowledge_input: str, result: dict) -> bool:
	"""Honesty rule (same as the bulk runner): a run that wrote 0 chunks is Skipped / No Text."""
	if result.get("status") == "success" and not result.get("chunks_created"):
		frappe.db.set_value(
			"Knowledge Input", knowledge_input, {"status": "Skipped", "skip_reason": "No Text"}
		)
		frappe.db.commit()
		return True
	return False


def is_due(frequency: str | None, last_run: datetime | None, now: datetime) -> bool:
	interval = RESYNC_INTERVALS.get(frequency or "")
	if not interval:
		return False
	return last_run is None or now - last_run >= interval


def queue_resync(knowledge_input: str) -> None:
	from huf.ai.knowledge.indexer import process_single_input

	frappe.db.set_value(
		"Knowledge Input",
		knowledge_input,
		{"status": "Pending", "error_message": None, "skip_reason": None, "attempts": 0},
	)
	enqueue_job(
		KIND_KNOWLEDGE,
		process_single_input,
		knowledge_input=knowledge_input,
		job_id=f"process_input_{knowledge_input}",
		deduplicate=True,
		enqueue_after_commit=True,
	)


def resync_due_urls() -> int:
	"""Scheduler entry (daily): fetch Web page inputs again when their re-sync interval has passed.

	Inputs already queued (Pending) or running (Processing) are left alone."""
	now = now_datetime()
	rows = frappe.get_all(
		"Knowledge Input",
		filters={
			"input_type": "URL",
			"resync_frequency": ("in", list(RESYNC_INTERVALS)),
			"status": ("not in", ("Pending", "Processing")),
		},
		fields=["name", "resync_frequency", "processed_at", "knowledge_source"],
		order_by="processed_at asc",
		limit=MAX_RESYNC_PER_RUN * 3,
	)
	queued = 0
	for row in rows:
		if queued >= MAX_RESYNC_PER_RUN:
			break
		if frappe.db.get_value("Knowledge Source", row.knowledge_source, "disabled"):
			continue
		if not is_due(row.resync_frequency, row.processed_at, now):
			continue
		queue_resync(row.name)
		queued += 1
	if queued:
		frappe.db.commit()
	return queued


@frappe.whitelist(methods=["POST"])
def resync_input(knowledge_input: str) -> dict:
	"""Fetch a Web page input again now. Needs write permission on the input and its source."""
	row = frappe.db.get_value(
		"Knowledge Input", knowledge_input, ["input_type", "knowledge_source", "status"], as_dict=True
	)
	# One error for "missing" and "forbidden", so the endpoint is not an existence oracle.
	if (
		not row
		or not frappe.has_permission("Knowledge Input", "write", doc=knowledge_input)
		or not frappe.has_permission("Knowledge Source", "write", doc=row.knowledge_source)
	):
		frappe.throw(_("Not permitted to re-sync this document"), frappe.PermissionError)
	if row.input_type != "URL":
		frappe.throw(_("Only web pages can be re-synced"))
	if row.status in ("Pending", "Processing"):
		frappe.throw(_("This page is already being indexed"))
	queue_resync(knowledge_input)
	return {"status": "queued"}
