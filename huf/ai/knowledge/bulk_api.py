# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Thin whitelisted API surface for bulk knowledge ingestion.

The frozen shapes live in docs/bulk-ingestion-contract.md; this module only
validates, creates the header, and enqueues the runner. Row creation and all
bookkeeping belong to bulk_runner.
"""

import json
import random
import re
import time

import frappe
from frappe import _
from frappe.utils import cint, now_datetime
from huf.ai.runtime.queues import KIND_KNOWLEDGE, enqueue_job

from .sources.origin import sanitize_source_config
from .bulk_runner import (
	ACTIVE_INGESTION_STATUSES,
	compute_progress,
	count_ingestion_items,
	run_ingestion,
	serialize_manifest,
	slice_job_id,
)

SERIES_RETRY_ATTEMPTS = 5
SERIES_BACKOFF_MS = (50, 400)

CHECKSUM_PATTERN = re.compile(r"^[0-9a-f]{64}$")


@frappe.whitelist(methods=["POST"])
def submit_files(knowledge_source: str, files):
	"""Submit a batch of files for bulk ingestion into a Knowledge Source.

	``files`` is a list (or JSON string) of
	``{"file": <File docname or file_url>, "external_key": str, "checksum": optional sha256 hex,
	"metadata": optional object validated against the source's metadata schema}``.
	"""
	if isinstance(files, str):
		files = json.loads(files)
	if not isinstance(files, list):
		frappe.throw(_("files must be a list of file entries"))
	if not files:
		frappe.throw(_("At least one file entry is required"))

	max_files = cint(frappe.conf.get("huf_bulk_max_files") or 1000)
	if len(files) > max_files:
		frappe.throw(
			_("Too many files: {0} exceeds the huf_bulk_max_files limit of {1}").format(
				len(files), max_files
			)
		)

	if not frappe.db.exists("Knowledge Source", knowledge_source):
		frappe.throw(_("Knowledge Source {0} does not exist").format(knowledge_source))
	source = frappe.get_doc("Knowledge Source", knowledge_source)
	if not frappe.has_permission("Knowledge Source", "write", doc=source):
		frappe.throw(_("Not permitted to write to Knowledge Source {0}").format(knowledge_source), frappe.PermissionError)

	existing = frappe.db.exists(
		"Knowledge Ingestion",
		{"knowledge_source": knowledge_source, "status": ("in", ACTIVE_INGESTION_STATUSES)},
	)
	if existing:
		frappe.throw(
			_("An ingestion ({0}) is already queued or running for this source").format(existing)
		)

	from huf.ai.knowledge.api.metadata import get_schema

	schema, enforce = get_schema(knowledge_source)

	# Per-entry validation and in-request dedup (last valid occurrence wins).
	valid_by_key = {}
	duplicates_in_request = 0
	rejected = []
	for index, raw in enumerate(files):
		entry, error = _validate_entry(raw, schema, enforce)
		if error:
			rejected.append({"index": index, "reason": error})
			continue
		if entry["external_key"] in valid_by_key:
			duplicates_in_request += 1
		valid_by_key[entry["external_key"]] = {"index": index, **entry}

	# File resolution + read permission per accepted entry.
	accepted = []
	for external_key, entry in valid_by_key.items():
		file_doc = _resolve_file(entry.get("file"))
		if not file_doc or not frappe.has_permission("File", "read", doc=file_doc):
			rejected.append(
				{
					"index": entry["index"],
					"reason": _("File not found or not readable: {0}").format(entry.get("file")),
				}
			)
			continue
		accepted.append(
			{
				"external_key": external_key,
				"checksum": entry.get("checksum"),
				"file": file_doc.name,
				"file_url": file_doc.file_url,
				"metadata": entry.get("metadata"),
			}
		)

	if not accepted:
		frappe.throw(_("No valid file entries were accepted"))

	ingestion = create_ingestion_header(knowledge_source, accepted)
	enqueue_first_slice(ingestion.name, accepted)

	return {
		"ingestion": ingestion.name,
		"status": "Queued",
		"total_items": len(accepted),
		"duplicates_in_request": duplicates_in_request,
		"rejected": rejected,
	}


def create_ingestion_header(
	knowledge_source: str,
	accepted: list | None = None,
	status: str = "Queued",
	source_kind: str = "Upload",
	source_config: dict | None = None,
):
	"""Insert the Knowledge Ingestion header (shared by submit_files and the
	bulk_sources scan jobs). Persists the manifest so recovery/retry slices can
	re-materialize without the enqueue args (M1 recovery contract)."""
	values = {
		"doctype": "Knowledge Ingestion",
		"knowledge_source": knowledge_source,
		"status": status,
		"source_kind": source_kind,
		"source_config": json.dumps(source_config, sort_keys=True) if source_config else None,
		"total_items": len(accepted or []),
	}
	if accepted:
		values["manifest_json"] = serialize_manifest(accepted)
	for attempt in range(1, SERIES_RETRY_ATTEMPTS + 1):
		# Re-checked on every attempt: after a rollback another request may have
		# created the active ingestion, so the earlier caller check is stale.
		existing = frappe.db.exists(
			"Knowledge Ingestion",
			{"knowledge_source": knowledge_source, "status": ("in", ACTIVE_INGESTION_STATUSES)},
		)
		if existing:
			frappe.throw(
				_("An ingestion ({0}) is already queued or running for this source").format(existing)
			)
		try:
			# The ING-{#####} autoname takes a FOR UPDATE on tabSeries, which can
			# raise a snapshot-isolation deadlock (1020) under concurrent starts.
			return frappe.get_doc(values).insert()
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			if attempt == SERIES_RETRY_ATTEMPTS:
				break
			time.sleep(random.uniform(*SERIES_BACKOFF_MS) / 1000)
	frappe.throw(_("Another import is starting right now; please try again."))


def enqueue_first_slice(ingestion_name: str, accepted: list) -> None:
	"""Enqueue slice 0 of the runner (the only way any source reaches it)."""
	enqueue_job(
		KIND_KNOWLEDGE,
		run_ingestion,
		legacy_queue="long",
		timeout=1500,
		enqueue_after_commit=True,
		deduplicate=True,
		job_id=slice_job_id(ingestion_name, 0),
		ingestion_name=ingestion_name,
		entries=accepted,
		slice=0,
	)


def _validate_entry(raw, schema=None, enforce=False) -> tuple[dict, str | None]:
	if not isinstance(raw, dict):
		return None, _("Each entry must be an object with file and external_key")

	external_key = str(raw.get("external_key") or "").strip()
	if not external_key:
		return None, _("external_key is required")
	if len(external_key) > 255:
		return None, _("external_key must be at most 255 characters")

	checksum = raw.get("checksum")
	if checksum:
		checksum = str(checksum).strip().lower()
		if not CHECKSUM_PATTERN.match(checksum):
			return None, _("checksum must be a 64-character sha256 hex digest")

	metadata = None
	if raw.get("metadata") not in (None, "", {}):
		from huf.ai.knowledge.metadata_schema import MetadataSchemaError, validate_metadata

		try:
			metadata = validate_metadata(raw.get("metadata"), schema, enforce=enforce)
		except MetadataSchemaError as exc:
			return None, _("Invalid metadata: {0}").format(exc)

	return {
		"external_key": external_key,
		"checksum": checksum or None,
		"file": raw.get("file"),
		"metadata": metadata,
	}, None


def _resolve_file(file_ref):
	"""Resolve a File by docname first, then by file_url (newest wins)."""
	if not file_ref:
		return None
	try:
		return frappe.get_doc("File", file_ref)
	except (frappe.DoesNotExistError, frappe.ValidationError):
		pass
	matches = frappe.get_all(
		"File",
		filters={"file_url": file_ref},
		fields=["name"],
		order_by="creation desc",
		limit=1,
	)
	if matches:
		return frappe.get_doc("File", matches[0].name)
	return None


@frappe.whitelist()
def get_ingestion_status(ingestion: str, include_items: int = 0, item_status=None, limit: int = 50, start: int = 0):
	"""Counts via a single GROUP BY; progress computed only when total > 0."""
	doc = frappe.get_doc("Knowledge Ingestion", ingestion)
	if not frappe.has_permission("Knowledge Ingestion", "read", doc=doc):
		frappe.throw(_("Not permitted to read Ingestion {0}").format(ingestion), frappe.PermissionError)
	_check_source_perm(doc.knowledge_source, "read")

	counts = count_ingestion_items(ingestion)
	chunks_written = counts.pop("chunks_written", 0)
	total = counts["total"]

	header = frappe.db.get_value(
		"Knowledge Ingestion",
		ingestion,
		["name", "knowledge_source", "status", "total_items", "submitted_by", "started_at", "finished_at", "error_message"],
		as_dict=True,
	)

	items = []
	if cint(include_items):
		filters = {"ingestion": ingestion}
		if item_status:
			filters["status"] = item_status
		item_fields = ["name", "external_key", "file_name", "status", "chunks_created", "attempts", "error_message", "skip_reason"]
		if frappe.get_meta("Knowledge Input").has_field("title"):
			item_fields.append("title")
		items = frappe.get_all(
			"Knowledge Input",
			filters=filters,
			fields=item_fields,
			order_by="creation asc",
			limit=cint(limit) or 50,
			start=cint(start) or 0,
		)

	return {
		"ingestion": header,
		"counts": counts,
		"progress": compute_progress(counts) if total > 0 else 0,
		"chunks_written": chunks_written,
		"items": items,
	}


@frappe.whitelist(methods=["POST"])
def retry_ingestion(ingestion: str, only_failed: int = 1):
	"""Error rows (and, with only_failed=0, Skipped/No Text rows) -> Pending; re-enqueue."""
	doc = frappe.get_doc("Knowledge Ingestion", ingestion)
	if not frappe.has_permission("Knowledge Ingestion", "write", doc=doc):
		frappe.throw(_("Not permitted to retry Ingestion {0}").format(ingestion), frappe.PermissionError)
	_check_source_perm(doc.knowledge_source, "write")

	if doc.status in ACTIVE_INGESTION_STATUSES:
		frappe.throw(_("Ingestion {0} is already {1}").format(ingestion, doc.status))
	other = frappe.db.exists(
		"Knowledge Ingestion",
		{
			"knowledge_source": doc.knowledge_source,
			"status": ("in", ACTIVE_INGESTION_STATUSES),
			"name": ("!=", ingestion),
		},
	)
	if other:
		frappe.throw(
			_("An ingestion ({0}) is already queued or running for this source").format(other)
		)

	rescheduled = 0
	for name in frappe.get_all(
		"Knowledge Input", filters={"ingestion": ingestion, "status": "Error"}, pluck="name"
	):
		frappe.db.set_value(
			"Knowledge Input", name, {"status": "Pending", "error_message": None, "attempts": 0}
		)
		rescheduled += 1

	if not cint(only_failed):
		for name in frappe.get_all(
			"Knowledge Input",
			filters={
				"ingestion": ingestion,
				"status": "Skipped",
				"skip_reason": "No Text",
				"file": ("is", "set"),
			},
			pluck="name",
		):
			frappe.db.set_value(
				"Knowledge Input", name, {"status": "Pending", "skip_reason": None, "attempts": 0}
			)
			rescheduled += 1

	frappe.db.set_value(
		"Knowledge Ingestion",
		ingestion,
		{"status": "Queued", "finished_at": None, "error_message": None, "slice_seq": 0},
	)
	frappe.db.commit()

	enqueue_job(
		KIND_KNOWLEDGE,
		run_ingestion,
		legacy_queue="long",
		timeout=1500,
		enqueue_after_commit=True,
		deduplicate=True,
		job_id=slice_job_id(ingestion, 0),
		ingestion_name=ingestion,
		entries=None,
		slice=0,
	)

	return {"ingestion": ingestion, "status": "Queued", "rescheduled": rescheduled}


@frappe.whitelist(methods=["POST"])
def cancel_ingestion(ingestion: str):
	"""Header -> Cancelled + finished_at; the runner checks the header at the slice boundary."""
	doc = frappe.get_doc("Knowledge Ingestion", ingestion)
	if not frappe.has_permission("Knowledge Ingestion", "write", doc=doc):
		frappe.throw(_("Not permitted to cancel Ingestion {0}").format(ingestion), frappe.PermissionError)
	_check_source_perm(doc.knowledge_source, "write")

	if doc.status not in ACTIVE_INGESTION_STATUSES:
		frappe.throw(_("Ingestion {0} is already {1}").format(ingestion, doc.status))

	frappe.db.set_value(
		"Knowledge Ingestion", ingestion, {"status": "Cancelled", "finished_at": now_datetime()}
	)
	frappe.db.commit()

	return {"ingestion": ingestion, "status": "Cancelled"}


@frappe.whitelist()
def list_ingestions(knowledge_source=None, limit: int = 20):
	if not frappe.has_permission("Knowledge Ingestion", "read"):
		frappe.throw(_("Not permitted to read Ingestions"), frappe.PermissionError)

	filters = {}
	if knowledge_source:
		filters["knowledge_source"] = knowledge_source

	# get_list (not get_all) so row-level / user permissions apply; then drop
	# ingestions of sources the caller cannot read.
	meta = frappe.get_meta("Knowledge Ingestion")
	origin_fields = [f for f in ("source_kind", "source_config") if meta.has_field(f)]
	rows = frappe.get_list(
		"Knowledge Ingestion",
		filters=filters,
		fields=[
			"name",
			"knowledge_source",
			"status",
			"total_items",
			"submitted_by",
			"started_at",
			"finished_at",
			"error_message",
			"modified",
			*origin_fields,
		],
		order_by="modified desc",
		limit_page_length=cint(limit) or 20,
	)

	rows = [r for r in rows if frappe.has_permission("Knowledge Source", "read", doc=r.knowledge_source)]
	if "source_config" in origin_fields:
		for r in rows:
			r["source_config"] = sanitize_source_config(r.get("source_config"))
	return {"ingestions": _with_submitter_names(rows)}


def _with_submitter_names(rows):
	"""Add ``submitted_by_name``: the submitter's full name when the user has one (id otherwise)."""
	ids = sorted({r.get("submitted_by") for r in rows if r.get("submitted_by")})
	names = {}
	if ids:
		names = dict(frappe.get_all("User", filters={"name": ["in", ids]}, fields=["name", "full_name"], as_list=True))
	for r in rows:
		r["submitted_by_name"] = names.get(r.get("submitted_by")) or r.get("submitted_by")
	return rows


def _check_source_perm(knowledge_source: str, ptype: str) -> None:
	if not frappe.has_permission("Knowledge Source", ptype, doc=knowledge_source):
		frappe.throw(
			_("Not permitted to {0} Knowledge Source {1}").format(ptype, knowledge_source),
			frappe.PermissionError,
		)
