"""Document event hooks for knowledge system."""

import frappe


def on_knowledge_source_created(doc, method):
	"""Initialize knowledge source after creation."""
	from .backends import get_backend
	from .indexer import _build_backend_config

	try:
		backend_class = get_backend(doc.knowledge_type)
		backend = backend_class()
		backend.initialize(doc.name, _build_backend_config(doc))
	except Exception as e:
		frappe.log_error(
			title="Knowledge Source Error",
			message=f"Error initializing knowledge source {doc.name}: {e!s}",
		)


def on_knowledge_source_updated(doc, method):
	"""Handle knowledge source updates."""
	# Check if chunking settings changed
	old_doc = doc.get_doc_before_save()
	if old_doc:
		if (
			old_doc.chunk_size != doc.chunk_size
			or old_doc.chunk_overlap != doc.chunk_overlap
			or (old_doc.get("chunking_strategy") or "Sentence") != (doc.get("chunking_strategy") or "Sentence")
			or (old_doc.get("parent_chunk_size") or 0) != (doc.get("parent_chunk_size") or 0)
			or (old_doc.get("child_chunk_size") or 0) != (doc.get("child_chunk_size") or 0)
		):
			# Chunking changed - suggest rebuild
			frappe.msgprint("Chunking settings changed. Consider rebuilding the index.", alert=True)
		elif (old_doc.get("pipeline_version") or "") != (doc.get("pipeline_version") or ""):
			frappe.msgprint(
				"Ingestion pipeline changed. Existing documents are flagged stale; consider rebuilding the index.",
				alert=True,
			)


def on_knowledge_source_deleted(doc, method=None):
	"""Remove the source's parent chunks. Index files and dependents are handled by the
	source's after_delete (sources/teardown.py), so nothing destructive runs before the link check."""
	from .parent_store import delete_parents_for_source

	delete_parents_for_source(doc.name)


def on_knowledge_input_deleted(doc, method):
	"""Remove chunks when input is deleted."""
	from .backends.factory import open_backend
	from .parent_store import delete_parents_for_input

	delete_parents_for_input(doc.name)

	try:
		source = frappe.get_doc("Knowledge Source", doc.knowledge_source)

		backend = open_backend(source)
		backend.delete_chunks(doc.name)

		# Update source stats
		from .indexer import update_source_stats

		update_source_stats(source, backend)
		recompute_source_status(source.name, exclude_input=doc.name)
	except Exception as e:
		frappe.log_error(
			title="Knowledge Input Cleanup Error",
			message=f"Error deleting chunks for input {doc.name}: {e!s}",
		)


def recompute_source_status(source_name, exclude_input=None):
	"""Derive source status/error from its remaining inputs.

	Error if any other input is in Error (latest message wins), else Ready.
	Concurrent Indexing/Rebuilding states are left alone. `exclude_input` is
	the input being deleted (on_trash still sees it).
	"""
	status = frappe.db.get_value("Knowledge Source", source_name, "status")
	if status in ("Indexing", "Rebuilding"):
		return
	filters = {"knowledge_source": source_name, "status": "Error"}
	if exclude_input:
		filters["name"] = ["!=", exclude_input]
	failed = frappe.get_all(
		"Knowledge Input", filters=filters, fields=["error_message"], order_by="modified desc", limit=1
	)
	if failed:
		values = {"status": "Error", "error_message": failed[0].error_message}
	else:
		values = {"status": "Ready", "error_message": None}
	frappe.db.set_value("Knowledge Source", source_name, values)
