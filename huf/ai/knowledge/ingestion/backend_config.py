"""Backend configuration assembled from a Knowledge Source document."""

import json
import os

import frappe


def _build_backend_config(source) -> dict:
	"""Build configuration dict for backend initialization.

	Includes chunking settings for all backends and adds embedding
	configuration for vector backends.
	"""
	config = {
		"chunk_size": source.chunk_size,
		"chunk_overlap": source.chunk_overlap,
	}

	if source.knowledge_type in ("sqlite_vec", "sqlite_hybrid", "chroma", "pgvector", "redis", "zvec", "weaviate", "faiss", "pinecone", "qdrant", "couchbase", "elasticsearch", "opensearch"):

		config["embedding_model"] = source.embedding_model
		config["vector_dimension"] = source.vector_dimension
		config["embedding_provider"] = getattr(source, "embedding_provider", None)

	if source.knowledge_type == "chroma":
		chroma_mode = getattr(source, "chroma_mode", "File") or "File"
		if chroma_mode == "Server":
			config["host"] = getattr(source, "chroma_host", None) or "localhost"
			config["port"] = int(getattr(source, "chroma_port", None) or 8000)
			config["ssl"] = bool(getattr(source, "chroma_ssl", False))

		else:
			from frappe.utils import get_files_path

			files_path = get_files_path(is_private=True)
			safe_name = frappe.scrub(source.name)
			config["persist_directory"] = os.path.join(files_path, "knowledge", f"{safe_name}_chroma")

	if source.knowledge_type == "pgvector":
		config.update(
			{
				"connection_mode": getattr(source, "pgvector_connection_mode", None) or "External PostgreSQL",
				"table_name": getattr(source, "pgvector_table_name", None) or "huf_knowledge_vectors",
				"distance_metric": getattr(source, "pgvector_distance_metric", None) or "cosine",
				"index_type": getattr(source, "pgvector_index_type", None) or "hnsw",
				"host": getattr(source, "pgvector_host", None) or "localhost",
				"port": int(getattr(source, "pgvector_port", None) or 5432),
				"database": getattr(source, "pgvector_database", None),
				"user": getattr(source, "pgvector_user", None),
				"password": source.get_password("pgvector_password"),
				"sslmode": getattr(source, "pgvector_sslmode", None) or "prefer",
			}
		)

	# Merge backend-specific advanced config; core fields above take precedence.
	from huf.huf.doctype.knowledge_source.advanced_secrets import full_advanced_config

	advanced_config = full_advanced_config(source)
	try:
		advanced_values = json.loads(advanced_config) if isinstance(advanced_config, str) else advanced_config
	except json.JSONDecodeError:
		advanced_values = {}

	if isinstance(advanced_values, dict):
		for key, value in advanced_values.items():
			if key not in config:
				config[key] = value

	return config
