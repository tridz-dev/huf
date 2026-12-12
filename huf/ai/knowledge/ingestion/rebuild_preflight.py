"""Refuse a rebuild that cannot succeed BEFORE the existing index is cleared.

``rebuild_knowledge_index`` clears the backend first (sqlite_vec drops the vec0 table, pgvector
deletes rows and may drop the table, Redis drops the index). When the embedding model returns a
different vector size than the source's Vector Dimension, every re-embed then fails and the old
index is already gone. One probe embedding up front turns that into a refusal that changes nothing.
"""

from __future__ import annotations

import frappe

VECTOR_TYPES = (
	"sqlite_vec", "sqlite_hybrid", "chroma", "pgvector", "redis", "zvec", "weaviate",
	"faiss", "pinecone", "qdrant", "couchbase", "elasticsearch", "opensearch",
)

PROBE_TEXT = "dimension probe"


def dimension_refusal(source) -> str | None:
	"""Plain-language reason the rebuild must not start, or None when it is safe to clear."""
	if source.knowledge_type not in VECTOR_TYPES or not source.get("embedding_model"):
		return None
	from huf.ai.knowledge.embedding import get_embedding, resolve_embedding_config

	cfg = resolve_embedding_config(source.name)
	expected = int(cfg["dimension"])
	try:
		vector = get_embedding(
			PROBE_TEXT,
			cfg["model"],
			api_key=cfg.get("api_key"),
			api_base=cfg.get("api_base"),
			dimensions=source.get("embedding_dimensions") or None,
		)
	except Exception as exc:
		from huf.ai.knowledge.ingestion.stored_reason import plain_reason

		return f"Rebuild not started, the existing index was kept: the embedding model could not be reached ({plain_reason(exc)})."
	actual = len(vector)
	if actual != expected:
		return (
			f"Rebuild not started, the existing index was kept: the embedding model returns {actual} "
			f"values but this source is set to {expected}. Change the dimension in Settings and rebuild."
		)
	return None


def record_refusal(source_name: str, message: str) -> None:
	"""Store the reason without touching status, chunk counts or the index."""
	frappe.db.rollback()
	frappe.db.set_value("Knowledge Source", source_name, "error_message", message, update_modified=False)
	frappe.db.commit()
