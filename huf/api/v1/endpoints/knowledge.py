"""Knowledge source and bulk-ingestion endpoints for the Huf public API (v1).

Thin wrappers over the existing knowledge engine
(`huf.ai.knowledge.bulk_sources_api`, `bulk_api`, `retriever`). Every
permission, path-traversal, root allow-list and single-active-ingestion rule
stays in that code: this module never bypasses it, it only maps Frappe
exceptions onto the v1 error envelope and returns allow-listed shapes
(credentials and raw `source_config` are never echoed).
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe

from huf.api.v1.context import RequestContext
from huf.api.v1.errors import (
	AuthorizationError,
	ConflictError,
	NotFoundError,
	ValidationError,
)
from huf.api.v1.scopes import require_scope

MAX_PAGE_LENGTH = 50
MAX_TOP_K = 20

# Kinds that need no external credentials; connection-bearing backends
# (pgvector, redis, pinecone...) must be configured in desk, never via API.
CREATABLE_KNOWLEDGE_TYPES = ("sqlite_fts", "sqlite_vec", "sqlite_hybrid")
CREATABLE_SCOPES = ("Site", "Workspace", "Agent", "Global")

_SOURCE_FIELDS = [
	"name",
	"source_name",
	"description",
	"knowledge_type",
	"scope",
	"status",
	"total_chunks",
	"total_inputs",
	"last_indexed_at",
	"error_message",
	"disabled",
	"embedding_model",
	"creation",
]
_CREATE_FIELDS = ("description", "embedding_provider", "embedding_model", "chunk_size", "chunk_overlap")


@contextmanager
def _frappe_errors():
	"""Translate Frappe exceptions raised by the wrapped engine into ApiErrors."""
	try:
		yield
	except (frappe.PermissionError, frappe.AuthenticationError) as exc:
		raise AuthorizationError(_message(exc, "Not permitted.")) from exc
	except frappe.DuplicateEntryError as exc:
		raise ConflictError("A record with this name already exists.") from exc
	except frappe.DoesNotExistError as exc:
		raise NotFoundError(_message(exc, "Not found.")) from exc
	except frappe.ValidationError as exc:
		raise ValidationError(_message(exc, "The request was invalid.")) from exc


def _message(exc: Exception, default: str) -> str:
	text = frappe.utils.strip_html(str(exc)).strip() if str(exc) else ""
	return text or default


def _body() -> dict:
	return frappe.local.form_dict


def _page() -> tuple[int, int]:
	form = _body()
	try:
		limit = int(form.get("limit") or MAX_PAGE_LENGTH)
	except (TypeError, ValueError):
		limit = MAX_PAGE_LENGTH
	try:
		offset = int(form.get("offset") or 0)
	except (TypeError, ValueError):
		offset = 0
	return max(1, min(limit, MAX_PAGE_LENGTH)), max(0, offset)


def _source_shape(row) -> dict:
	return {
		"id": row["name"],
		"name": row.get("source_name"),
		"description": row.get("description"),
		"knowledge_type": row.get("knowledge_type"),
		"scope": row.get("scope"),
		"status": row.get("status"),
		"total_chunks": row.get("total_chunks") or 0,
		"total_inputs": row.get("total_inputs") or 0,
		"last_indexed_at": row.get("last_indexed_at"),
		"error_message": row.get("error_message"),
		"disabled": bool(row.get("disabled")),
		"embedding_model": row.get("embedding_model"),
		"created_at": row.get("creation"),
	}


def _readable_source(source_id: str) -> dict:
	"""Source row the caller may read; missing and unreadable are indistinguishable."""
	if not source_id or not frappe.db.exists("Knowledge Source", source_id):
		raise NotFoundError(f"Knowledge source '{source_id}' was not found.")
	if not frappe.has_permission("Knowledge Source", "read", doc=source_id):
		raise NotFoundError(f"Knowledge source '{source_id}' was not found.")
	return frappe.db.get_value("Knowledge Source", source_id, _SOURCE_FIELDS, as_dict=True)


def handle_list_sources(context: RequestContext) -> dict:
	"""GET /knowledge/sources - sources the caller may read."""
	require_scope(context, "knowledge:read")
	limit, offset = _page()
	rows = frappe.get_list(
		"Knowledge Source",
		fields=_SOURCE_FIELDS,
		order_by="modified desc",
		limit=limit,
		start=offset,
	)
	has_more = len(rows) == limit
	return {
		"sources": [_source_shape(r) for r in rows],
		"has_more": has_more,
		"cursor": offset + limit if has_more else None,
	}


def handle_get_source(context: RequestContext, source_id: str) -> dict:
	"""GET /knowledge/sources/{id}."""
	require_scope(context, "knowledge:read")
	return _source_shape(_readable_source(source_id))


def handle_create_source(context: RequestContext) -> dict:
	"""POST /knowledge/sources - create a credential-free knowledge source."""
	require_scope(context, "knowledge:write")
	form = _body()
	name = (form.get("source_name") or form.get("name") or "").strip()
	if not name:
		raise ValidationError("source_name is required.")
	knowledge_type = form.get("knowledge_type") or "sqlite_fts"
	if knowledge_type not in CREATABLE_KNOWLEDGE_TYPES:
		raise ValidationError(
			f"knowledge_type must be one of {', '.join(CREATABLE_KNOWLEDGE_TYPES)}; "
			"configure other backends in the desk."
		)
	scope = form.get("scope") or "Site"
	if scope not in CREATABLE_SCOPES:
		raise ValidationError(f"scope must be one of {', '.join(CREATABLE_SCOPES)}.")
	if not frappe.has_permission("Knowledge Source", "create"):
		raise AuthorizationError("Not permitted to create knowledge sources.")

	values = {k: form[k] for k in _CREATE_FIELDS if form.get(k) is not None}
	with _frappe_errors():
		doc = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": name,
				"knowledge_type": knowledge_type,
				"scope": scope,
				**values,
			}
		).insert()
	return _source_shape(_readable_source(doc.name))


def handle_start_import(context: RequestContext, source_id: str) -> dict:
	"""POST /knowledge/sources/{id}/imports - body `{source_kind, config}`."""
	require_scope(context, "knowledge:write")
	form = _body()
	source_kind = form.get("source_kind")
	if not source_kind:
		raise ValidationError("source_kind is required.")
	if form.get("config") is None:
		raise ValidationError("config is required.")

	_readable_source(source_id)

	from huf.ai.knowledge.bulk_runner import ACTIVE_INGESTION_STATUSES
	from huf.ai.knowledge.bulk_sources_api import start_import

	active = frappe.db.exists(
		"Knowledge Ingestion",
		{"knowledge_source": source_id, "status": ("in", ACTIVE_INGESTION_STATUSES)},
	)
	if active:
		raise ConflictError(f"An import ({active}) is already queued or running for this source.")

	with _frappe_errors():
		result = start_import(source_id, source_kind, form.get("config"))
	return {
		"id": result["ingestion"],
		"source_id": source_id,
		"status": result["status"],
		"source_kind": result["source_kind"],
	}


def _readable_ingestion(import_id: str):
	if not import_id or not frappe.db.exists("Knowledge Ingestion", import_id):
		raise NotFoundError(f"Import '{import_id}' was not found.")
	doc = frappe.get_doc("Knowledge Ingestion", import_id)
	if not frappe.has_permission("Knowledge Ingestion", "read", doc=doc) or not frappe.has_permission(
		"Knowledge Source", "read", doc=doc.knowledge_source
	):
		raise NotFoundError(f"Import '{import_id}' was not found.")
	return doc


def handle_get_import(context: RequestContext, import_id: str) -> dict:
	"""GET /knowledge/imports/{id} - status, counts and progress."""
	require_scope(context, "knowledge:read")
	_readable_ingestion(import_id)

	from huf.ai.knowledge.bulk_api import get_ingestion_status

	form = _body()
	include_items = 1 if str(form.get("include_items") or "0") in ("1", "true", "True") else 0
	with _frappe_errors():
		status = get_ingestion_status(import_id, include_items=include_items, limit=form.get("limit") or 50, start=form.get("offset") or 0)
	header = status["ingestion"] or {}
	out = {
		"id": header.get("name", import_id),
		"source_id": header.get("knowledge_source"),
		"status": header.get("status"),
		"total_items": header.get("total_items"),
		"started_at": header.get("started_at"),
		"finished_at": header.get("finished_at"),
		"error_message": header.get("error_message"),
		"counts": status["counts"],
		"progress": status["progress"],
		"chunks_written": status["chunks_written"],
	}
	if include_items:
		out["items"] = status["items"]
	return out


def handle_cancel_import(context: RequestContext, import_id: str) -> dict:
	"""POST /knowledge/imports/{id}/cancel."""
	require_scope(context, "knowledge:write")
	doc = _readable_ingestion(import_id)

	from huf.ai.knowledge.bulk_runner import ACTIVE_INGESTION_STATUSES

	if doc.status not in ACTIVE_INGESTION_STATUSES:
		raise ConflictError(f"Import '{import_id}' is already {doc.status}.")

	from huf.ai.knowledge.bulk_api import cancel_ingestion

	with _frappe_errors():
		result = cancel_ingestion(import_id)
	return {"id": result["ingestion"], "status": result["status"]}


def handle_search_source(context: RequestContext, source_id: str) -> dict:
	"""POST /knowledge/sources/{id}/search - body `{query, top_k}`."""
	require_scope(context, "knowledge:read")
	form = _body()
	query = (form.get("query") or "").strip()
	if not query:
		raise ValidationError("query is required.")
	try:
		top_k = int(form.get("top_k") or 5)
	except (TypeError, ValueError):
		raise ValidationError("top_k must be an integer.") from None
	top_k = max(1, min(top_k, MAX_TOP_K))

	_readable_source(source_id)

	from huf.ai.knowledge.retriever import knowledge_search

	with _frappe_errors():
		results = knowledge_search(query=query, knowledge_source=source_id, top_k=top_k)
	return {"source_id": source_id, "query": query, "results": results}
