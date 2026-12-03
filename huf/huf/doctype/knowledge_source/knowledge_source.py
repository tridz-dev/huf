# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document

VECTOR_KNOWLEDGE_TYPES = {"sqlite_vec", "chroma", "pgvector", "redis", "zvec", "weaviate", "faiss", "pinecone", "qdrant", "elasticsearch", "opensearch"}
EXTERNAL_NAME_TYPES = {"chroma", "pgvector", "redis", "weaviate", "pinecone", "qdrant", "elasticsearch", "opensearch"}

PGVECTOR_DISTANCE_METRICS = {"cosine", "l2", "inner_product"}
PGVECTOR_INDEX_TYPES = {"none", "hnsw", "ivfflat"}
PGVECTOR_SSLMODES = {"prefer", "require", "disable", "allow", "verify-ca", "verify-full"}


class KnowledgeSource(Document):
	def before_validate(self):
		from huf.huf.doctype.knowledge_source import advanced_secrets

		self.set_defaults()
		advanced_secrets.before_validate(self)

	def on_update(self):
		from huf.huf.doctype.knowledge_source import advanced_secrets

		advanced_secrets.on_update(self)

	def get_advanced_secrets(self) -> dict:
		from huf.huf.doctype.knowledge_source import advanced_secrets

		return advanced_secrets.load_secrets(self.name)

	def as_dict(self, *args, **kwargs):
		"""API responses (get, getdoc, save) never carry stored secrets; backends read the attribute directly."""
		from huf.ai.knowledge.api.secret_mask import mask_config

		data = super().as_dict(*args, **kwargs)
		if data.get("advanced_config"):
			data["advanced_config"] = mask_config(data["advanced_config"])
		if data.get("external_secret"):
			# Encrypted Password field: the client only ever sees a placeholder, never the stored credential.
			data["external_secret"] = "*" * 8
		return data

	def validate(self):
		from huf.ai.knowledge.ingestion.storage_names import check_storage_name

		check_storage_name(self)
		self.validate_chunk_settings()
		self.validate_vector_settings()
		self.validate_pgvector_settings()
		self.validate_pinecone_index_name()
		self.validate_external_http_settings()
		self.validate_external_mcp_settings()
		self.validate_rerank_settings()
		self.validate_pipeline_stages()
		self.validate_metadata_schema()
		self._warn_if_embedding_changed()

	def validate_metadata_schema(self):
		from huf.ai.knowledge.api.metadata import apply_schema_to_doc

		apply_schema_to_doc(self)

	def validate_pipeline_stages(self):
		from huf.ai.knowledge.pipeline.runner import source_pipeline_hash

		try:
			self.pipeline_version = source_pipeline_hash(self)
		except ValueError as exc:
			frappe.throw(_("Invalid ingestion pipeline: {0}").format(exc))

	def set_defaults(self):
		if not self.chunk_size:
			self.chunk_size = 512
		if not self.chunk_overlap:
			self.chunk_overlap = 50
		if not self.status:
			self.status = "Pending"
		if self.is_new() and not self.score_threshold_mode:
			# New sources get comparable scores; existing rows stay blank (= raw).
			self.score_threshold_mode = "normalized"
		if self.knowledge_type == "pgvector":
			if not self.pgvector_connection_mode:
				self.pgvector_connection_mode = "External PostgreSQL"
			if not self.pgvector_table_name:
				self.pgvector_table_name = "huf_knowledge_vectors"
			if not self.pgvector_distance_metric:
				self.pgvector_distance_metric = "cosine"
			if not self.pgvector_index_type:
				self.pgvector_index_type = "hnsw"
			if not self.pgvector_sslmode:
				self.pgvector_sslmode = "prefer"

	def validate_chunk_settings(self):
		if self.chunk_size and self.chunk_size < 100:
			frappe.throw(_("Chunk size must be at least 100 characters"))
		if self.chunk_overlap and self.chunk_overlap >= self.chunk_size:
			frappe.throw(_("Chunk overlap must be less than chunk size"))
		if self.get("chunking_strategy") == "Parent-Child":
			if not self.parent_chunk_size:
				self.parent_chunk_size = 2048
			if not self.child_chunk_size:
				self.child_chunk_size = 512
			if self.child_chunk_size < 50:
				frappe.throw(_("Child chunk size must be at least 50"))
			if self.parent_chunk_size <= self.child_chunk_size:
				frappe.throw(_("Parent chunk size must be larger than child chunk size"))
			if self.parent_chunk_size > 8192:
				frappe.throw(_("Parent chunk size must be at most 8192"))

	def validate_vector_settings(self):
		from huf.ai.knowledge.library.embedding_dimensions import apply_embedding_size

		apply_embedding_size(self)
		if self.knowledge_type in VECTOR_KNOWLEDGE_TYPES:
			if not self.embedding_model:
				frappe.throw(_("Embedding Model is required for vector knowledge types"))
			self.require_embedding_provider()
			if not self.vector_dimension or self.vector_dimension <= 0:
				frappe.throw(_("Vector Dimension must be a positive integer for vector knowledge types"))

		if self.knowledge_type == "sqlite_vec":
			from huf.ai.knowledge.backends.sqlite_vec_backend import check_sqlite_vec_available

			if not check_sqlite_vec_available():
				frappe.throw(
					_(
						"sqlite_vec requires loadable SQLite extensions. "
						"Install pysqlite3-binary: pip install pysqlite3-binary. "
						"Or use sqlite_fts for keyword search."
					)
				)

	def require_embedding_provider(self):
		"""A bare model name with no provider is sent to the wrong service. Existing sources stay as they are."""
		from huf.ai.knowledge.ingestion.embedding_model_id import NO_PROVIDER_MESSAGE, needs_provider

		changed = self.is_new() or self.has_value_changed("embedding_model") or self.has_value_changed("embedding_provider")
		if changed and not self.embedding_provider and needs_provider(self.embedding_model):
			frappe.throw(_(NO_PROVIDER_MESSAGE))

	def validate_pinecone_index_name(self):
		if self.knowledge_type != "pinecone":
			return
		import json

		from huf.ai.knowledge.backends.pinecone_backend import INDEX_NAME_RULE_MESSAGE, is_valid_index_name

		config = self.advanced_config or {}
		if isinstance(config, str):
			try:
				config = json.loads(config or "{}")
			except ValueError:
				return
		if not is_valid_index_name((config or {}).get("pinecone_index_name")):
			frappe.throw(_(INDEX_NAME_RULE_MESSAGE))
	def validate_rerank_settings(self):
		if not self.get("rerank_enabled"):
			return
		if not self.get("rerank_model"):
			frappe.throw(_("Rerank Model is required when reranking is enabled"))
		min_score = self.get("rerank_min_score") or 0
		if min_score < 0 or min_score > 1:
			frappe.throw(_("Rerank Minimum Score must be between 0 and 1"))
		if (self.get("rerank_candidates") or 0) > 200:
			frappe.throw(_("Rerank Candidates cannot exceed 200"))
		local = bool(
			self.get("rerank_provider")
			and frappe.db.get_value("AI Provider", self.rerank_provider, "is_local_llm")
		)
		if not local and not self.get("rerank_allow_external"):
			frappe.throw(
				_(
					"Reranking sends chunk text to the rerank provider. Tick 'Allow Sending Chunks to "
					"External Provider' or use a local provider."
				)
			)

	def validate_external_http_settings(self):
		if self.knowledge_type != "external_http":
			return
		import json

		from huf.ai.knowledge.backends.external_http_backend import ExternalHTTPBackend

		try:
			config = json.loads(self.advanced_config or "{}")
			ExternalHTTPBackend.validate_config(config)
		except (ValueError, TypeError) as exc:
			frappe.throw(_("Invalid External HTTP configuration: {0}").format(exc))
		# Nothing is indexed locally, so a read-only source is queryable straight away.
		if self.status in (None, "", "Pending"):
			self.status = "Ready"

	def validate_external_mcp_settings(self):
		if self.knowledge_type != "external_mcp":
			return
		import json

		from huf.ai.knowledge.backends.external_mcp_backend import ExternalMCPBackend

		try:
			config = json.loads(self.advanced_config or "{}")
			ExternalMCPBackend.validate_config(config)
		except (ValueError, TypeError) as exc:
			frappe.throw(_("Invalid External MCP configuration: {0}").format(exc))
		if self.status in (None, "", "Pending"):
			self.status = "Ready"

	def validate_pgvector_settings(self):
		if self.knowledge_type != "pgvector":
			return

		if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", self.pgvector_table_name or ""):
			frappe.throw(_("PGVector Table Name must be a valid PostgreSQL identifier"))

		if self.pgvector_distance_metric not in PGVECTOR_DISTANCE_METRICS:
			frappe.throw(_("Invalid PGVector Distance Metric"))

		if self.pgvector_index_type not in PGVECTOR_INDEX_TYPES:
			frappe.throw(_("Invalid PGVector Index Type"))

		if self.pgvector_sslmode not in PGVECTOR_SSLMODES:
			frappe.throw(_("Invalid PGVector SSL Mode"))

		if self.pgvector_connection_mode == "External PostgreSQL":
			missing_fields = []
			for fieldname, label in {
				"pgvector_host": "Host",
				"pgvector_port": "Port",
				"pgvector_database": "Database",
				"pgvector_user": "User",
			}.items():
				if not self.get(fieldname):
					missing_fields.append(label)

			if missing_fields:
				frappe.throw(_("Missing PGVector connection fields: {0}").format(", ".join(missing_fields)))

			if int(self.pgvector_port or 0) <= 0:
				frappe.throw(_("PGVector Port must be a positive integer"))

		elif self.pgvector_connection_mode == "Site PostgreSQL":
			if frappe.conf.db_type != "postgres":
				frappe.throw(
					_(
						"Site PostgreSQL mode requires the Frappe site database to be PostgreSQL. "
						"Use External PostgreSQL for MariaDB-backed sites."
					)
				)
		else:
			frappe.throw(_("Invalid PGVector Connection Mode"))

	def _warn_if_embedding_changed(self):
		"""Warn if embedding model/provider changed and chunks already exist."""
		if self.is_new():
			return
		if not self.total_chunks:
			return
		# Check if embedding_model or embedding_provider changed
		old_model = frappe.db.get_value("Knowledge Source", self.name, "embedding_model")
		old_provider = frappe.db.get_value("Knowledge Source", self.name, "embedding_provider")
		old_size = frappe.db.get_value("Knowledge Source", self.name, "embedding_dimensions") or None
		size_changed = old_size != (self.get("embedding_dimensions") or None)
		if old_model != self.embedding_model or old_provider != self.embedding_provider or size_changed:
			frappe.msgprint(
				_(
					"Warning: You changed the embedding model or provider, but this Knowledge Source "
					"already has {0} indexed chunks. Existing chunks were embedded with a different "
					"model and will return incorrect search results. "
					"Use 'Rebuild Index' to re-embed all chunks with the new model."
				).format(self.total_chunks),
				title=_("Embedding Provider Changed"),
				indicator="orange",
			)

	def before_save(self):
		from huf.huf.doctype.knowledge_source import advanced_secrets

		self.set_defaults()
		advanced_secrets.before_save(self)

	def on_trash(self):
		# Frappe runs on_trash BEFORE the link check: stay non-destructive, only snapshot.
		from huf.ai.knowledge.sources.teardown import snapshot_teardown

		self.flags.teardown_snapshot = snapshot_teardown(self)

	def after_delete(self):
		# Reached only once the delete is certain (links checked, row removed).
		from huf.ai.knowledge.sources.teardown import delete_dependents, delete_index_file, run_teardown

		delete_dependents(self.name)
		delete_index_file(self)
		snapshot = self.flags.get("teardown_snapshot")
		if snapshot:
			run_teardown(snapshot)

	def after_rename(self, old, new, merge=False):
		from huf.ai.knowledge.sources.teardown import rename_local_storage

		rename_local_storage(old, new)
		if self.knowledge_type in EXTERNAL_NAME_TYPES:
			frappe.logger("huf").warning(
				f"Knowledge Source renamed {old} -> {new}: its external index keeps the old name."
			)


@frappe.whitelist(methods=["POST"])
def rebuild_index(knowledge_source: str):
	"""Trigger a full index rebuild for the knowledge source (POST only: it changes data)."""
	from huf.ai.knowledge.indexer import rebuild_knowledge_index

	doc = frappe.get_doc("Knowledge Source", knowledge_source)
	doc.check_permission("write")
	doc.status = "Rebuilding"
	doc.save()

	frappe.enqueue(
		rebuild_knowledge_index,
		queue="long",
		knowledge_source=knowledge_source,
		job_id=f"rebuild_index_{knowledge_source}",
		deduplicate=True,
	)

	return {"status": "queued", "message": _("Index rebuild has been queued")}


@frappe.whitelist()
def test_search(
	knowledge_source: str,
	query: str,
	top_k: int = 5,
	mode: str | None = None,
	min_score: float | None = None,
	filters=None,
	sources=None,
	document_filter: str | None = None,
	detailed: int = 0,
):
	"""Test search against a knowledge source (same code path as the agent tool).

	Returns the chunk list by default. With ``detailed`` it returns the playground
	payload: results, excluded chunks, diagnostics, token preview and stats.
	"""
	from huf.ai.api_support import require_permission
	from huf.ai.knowledge.api.safe_input import require_query
	from huf.ai.knowledge.insights.playground import playground_search

	require_permission(frappe.has_permission("Knowledge Source", "read", knowledge_source), "Not permitted to read this Knowledge Source")
	query = require_query(query)
	if not query.strip():
		return {"results": [], "excluded": [], "diagnostics": [], "stats": {}, "modes": {}, "token_preview": None} if int(detailed) else []
	out = playground_search(
		knowledge_source, query, top_k=top_k, mode=mode, min_score=min_score, filters=filters,
		sources=sources, document_filter=document_filter,
	)
	for key in ("results", "excluded"):
		out[key] = _add_input_info(out[key], knowledge_source)
	if not int(detailed) and out.get("errors") and not out["results"]:
		# A failed search must not read as "no results": the plain list has no room for errors.
		frappe.throw(_("This source could not be searched. {0}").format(out["errors"][0]["reason"]))
	return out if int(detailed) else out["results"]


@frappe.whitelist()
def get_attached_agents(knowledge_source: str):
	"""Agents (writable by the caller) that use this source, with their retrieval settings."""
	from huf.ai.api_support import require_permission
	from huf.ai.knowledge.insights.playground import attached_agents

	require_permission(frappe.has_permission("Knowledge Source", "read", knowledge_source), "Not permitted to read this Knowledge Source")
	return attached_agents(knowledge_source)


@frappe.whitelist(methods=["POST"])
def apply_search_settings(agent: str, knowledge_source: str, top_k=None, min_score=None, mode=None):
	"""Write playground settings (Top K, min score, mode) onto an agent's knowledge row."""
	from huf.ai.knowledge.insights.playground import apply_to_agent

	if not frappe.has_permission("Knowledge Source", "read", knowledge_source):
		frappe.throw(_("Not permitted to read Knowledge Source {0}").format(knowledge_source), frappe.PermissionError)
	return apply_to_agent(agent, knowledge_source, top_k=top_k, min_score=min_score, mode=mode)


def _add_input_info(results, knowledge_source: str):
	"""Additively tag each result with input_id / input_title (Knowledge Input)."""
	results = list(results or [])
	for r in results:
		meta = r.get("metadata") or {}
		r["input_id"] = meta.get("input_id") or None
		r["input_title"] = None

	ids = {r["input_id"] for r in results if r["input_id"]}
	by_id, by_label = {}, {}
	if results:
		rows = frappe.get_all(
			"Knowledge Input",
			filters={"knowledge_source": knowledge_source},
			fields=["name", "title", "file_name"],
			limit_page_length=0,
		)
		for row in rows:
			label = (row.get("title") or "").strip() or row.get("file_name")
			if row["name"] in ids:
				by_id[row["name"]] = label
			for key in (row.get("title"), row.get("file_name")):
				if key:
					by_label.setdefault(key.strip(), row["name"])

	for r in results:
		meta = r.get("metadata") or {}
		if r["input_id"] is None:
			r["input_id"] = by_label.get((r.get("title") or meta.get("source_title") or "").strip())
		r["input_title"] = by_id.get(r["input_id"]) or meta.get("source_title") or r.get("title")
	return results


@frappe.whitelist(methods=["POST"])
def test_connection(knowledge_source: str):
	"""Test pgvector connection and embedding config for a Knowledge Source.

	Needs write permission on the source (it spends the stored embedding key). Failures are summarised in
	plain words; raw exceptions (hosts, DSNs, keys) are never returned.
	"""
	from huf.ai.knowledge.api.safe_input import run_with_deadline

	doc = frappe.get_doc("Knowledge Source", knowledge_source)
	doc.check_permission("write")

	results = {}

	# Test pgvector connection
	if doc.knowledge_type == "pgvector":

		def probe_pgvector():
			from huf.ai.knowledge.backends.pgvector_backend import PGVectorBackend
			from huf.ai.knowledge.indexer import _build_backend_config

			backend = PGVectorBackend()
			backend.initialize(knowledge_source, _build_backend_config(doc))
			return backend.get_stats()

		try:
			stats = run_with_deadline(probe_pgvector)
			results["pgvector"] = {"status": "ok", "chunk_count": stats.get("chunk_count", 0)}
		except Exception as e:
			results["pgvector"] = {"status": "error", "message": _safe_probe_message(e)}

	if doc.knowledge_type == "external_http":
		try:
			from huf.ai.knowledge.backends.external_http_backend import ExternalHTTPBackend
			from huf.ai.knowledge.indexer import _build_backend_config

			backend = ExternalHTTPBackend()
			backend.initialize(knowledge_source, _build_backend_config(doc))
			ok, message = backend.test_connection()
			results["external_http"] = {"status": "ok" if ok else "error", "message": message[:300]}
		except Exception as e:
			results["external_http"] = {"status": "error", "message": str(e)[:300]}

	if doc.knowledge_type == "external_mcp":
		try:
			from huf.ai.knowledge.backends.external_mcp_backend import ExternalMCPBackend
			from huf.ai.knowledge.indexer import _build_backend_config

			ExternalMCPBackend().initialize(knowledge_source, _build_backend_config(doc))
			results["external_mcp"] = {"status": "ok", "message": "MCP server found; configuration valid"}
		except Exception as e:
			results["external_mcp"] = {"status": "error", "message": str(e)[:300]}

	# Test embedding config
	if doc.embedding_model:

		def probe_embedding():
			from huf.ai.knowledge.embedding import get_embedding, resolve_embedding_config

			config = resolve_embedding_config(knowledge_source)
			return get_embedding(
				"connection test",
				model=config["model"],
				api_key=config.get("api_key"),
				api_base=config.get("api_base"),
				dimensions=config.get("dimensions"),
			)

		try:
			embedding = run_with_deadline(probe_embedding)
			results["embedding"] = {"status": "ok", "dimension": len(embedding)}
		except Exception as e:
			results["embedding"] = {"status": "error", "message": _safe_probe_message(e)}

	all_ok = all(v["status"] == "ok" for v in results.values())
	return {
		"success": all_ok,
		"results": results,
		"message": _("All connections OK") if all_ok else _("One or more connections failed — see details"),
	}


def _safe_probe_message(exc: Exception) -> str:
	"""A plain sentence for a failed probe; the raw error goes to the error log, not to the caller."""
	from huf.ai.knowledge.library.reasons import friendly_reason

	frappe.log_error(title="Knowledge connection test failed", message=frappe.get_traceback())
	return friendly_reason(str(exc), source=True)
