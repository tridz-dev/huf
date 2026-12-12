# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""PostgreSQL/PGVector backend using the LlamaIndex adapter."""

import inspect
import re
from typing import Any, ClassVar

import frappe
from frappe import _

from huf.ai.knowledge.filters import FilterCapabilities, InvalidFilterError
from huf.ai.knowledge.library.external_errors import DB_EXTENSION, database_reason

from . import BackendNotInitializedError, ChunkResult, KnowledgeBackend
from .llamaindex_base import COMPARISON_OPERATORS, LLAMAINDEX_AVAILABLE, LlamaIndexBackend

try:
	from llama_index.vector_stores.postgres import PGVectorStore
	from sqlalchemy import create_engine, text

	PGVECTOR_DEPS_AVAILABLE = True
except ImportError:
	PGVECTOR_DEPS_AVAILABLE = False


VALID_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


_UNSAFE_PG_VALUE = re.compile(r"['\\]|(?<![:\w\\]):\w")


class PGVectorBackend(LlamaIndexBackend, KnowledgeBackend):
	"""PostgreSQL/pgvector backend for HUF knowledge storage.

	This mirrors the Chroma backend pattern: HUF resolves and generates
	embeddings, while LlamaIndex owns the vector-store adapter behavior.
	"""

	_backend_type = "pgvector"
	# Everything except ``contains``/``exists``/``not``; ISO dates compare as text.
	_filter_capabilities = FilterCapabilities(
		operators=COMPARISON_OPERATORS, supports_or=True, typed_numeric=True, typed_date=True,
	)

	PGVECTOR_DISTANCE_TO_OPS: ClassVar[dict[str, str]] = {
		"cosine": "vector_cosine_ops",
		"l2": "vector_l2_ops",
		"inner_product": "vector_ip_ops",
	}

	# pgvector's hnsw/ivfflat indexes on `vector` columns cap at 2000 dimensions;
	# `halfvec` indexes go up to 4000.
	MAX_INDEXED_VECTOR_DIMS: ClassVar[int] = 2000
	MAX_INDEXED_HALFVEC_DIMS: ClassVar[int] = 4000

	def __init__(self):
		super().__init__()
		self.table_name = "huf_knowledge_vectors"
		self.dimension = 1536
		self.connection_mode = "External PostgreSQL"

	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		return [
			{
				"key": "hnsw_m",
				"label": "HNSW M",
				"type": "number",
				"default": 16,
				"min": 4,
				"max": 200,
				"help_text": "Max connections per node in the HNSW graph. Higher values improve recall at the cost of more memory and slower index builds.",
				"visible_when": {"pgvector_index_type": "hnsw"},
			},
			{
				"key": "hnsw_ef_construction",
				"label": "HNSW EF Construction",
				"type": "number",
				"default": 64,
				"min": 4,
				"max": 1000,
				"help_text": "Size of the dynamic candidate list used during HNSW index construction. Higher values improve index quality at the cost of build time.",
				"visible_when": {"pgvector_index_type": "hnsw"},
			},
			{
				"key": "hnsw_ef_search",
				"label": "HNSW EF Search",
				"type": "number",
				"default": 40,
				"min": 1,
				"max": 1000,
				"help_text": "Size of the dynamic candidate list used during HNSW search. Higher values improve recall at the cost of search speed.",
				"visible_when": {"pgvector_index_type": "hnsw"},
			},
			{
				"key": "hybrid_search",
				"label": "Hybrid Search",
				"type": "boolean",
				"default": False,
				"help_text": "Combine vector similarity with full-text keyword search when supported by the backend.",
			},
		]

	def _check_dependencies(self) -> None:
		if not LLAMAINDEX_AVAILABLE or not PGVECTOR_DEPS_AVAILABLE:
			frappe.throw(
				_(
					"llama-index-vector-stores-postgres is required for pgvector knowledge sources. "
					"Install it with: pip install llama-index-vector-stores-postgres"
				)
			)

	def _validate_config(self) -> None:
		self.table_name = self.config.get("table_name") or "huf_knowledge_vectors"
		self.dimension = int(self.config.get("vector_dimension") or 1536)
		self.connection_mode = self.config.get("connection_mode") or "External PostgreSQL"

		if not VALID_IDENTIFIER.match(self.table_name):
			frappe.throw(_("PGVector table name must be a valid PostgreSQL identifier"))
		if self.dimension <= 0:
			frappe.throw(_("PGVector vector dimension must be positive"))

	def _before_create_vector_store(self) -> None:
		self._ensure_pgvector_extension()

	def _create_vector_store(self) -> Any:
		return PGVectorStore.from_params(**self._get_connection_params())

	def _get_connection_params(self) -> dict[str, Any]:
		params = {
			"table_name": self.table_name,
			"embed_dim": self.dimension,
			"use_jsonb": True,
			"hybrid_search": bool(self.config.get("hybrid_search")),
		}

		index_type = self.config.get("index_type")
		if index_type == "hnsw":
			use_halfvec = False
			skip_index = False
			existing_type = None
			if self.dimension > self.MAX_INDEXED_VECTOR_DIMS:
				existing_type = self._get_existing_embedding_column_type()
				if existing_type == "halfvec":
					use_halfvec = True
				elif (
					existing_type is None
					and self.dimension <= self.MAX_INDEXED_HALFVEC_DIMS
					and "use_halfvec" in inspect.signature(PGVectorStore.from_params).parameters
				):
					use_halfvec = True
				else:
					skip_index = True

			from huf.ai.knowledge.library.search_note import exact_scan_note, set_search_note

			set_search_note(self.knowledge_source, exact_scan_note(self.dimension) if skip_index else None)
			if skip_index:
				frappe.logger().warning(
					f"PGVector: {self.dimension}-dimension embeddings exceed the "
					f"{self.MAX_INDEXED_VECTOR_DIMS}-dimension limit for hnsw indexes on a `vector` "
					f"column (table {self._get_sql_table_name()}); no index will be created and "
					"exact (sequential) search is used. To get an index, use an embedding model "
					f"with {self.MAX_INDEXED_VECTOR_DIMS} or fewer dimensions (or reduced output "
					"dimensionality), or create a new knowledge source so a halfvec table is created."
				)
			else:
				hnsw_kwargs = {
					"hnsw_m": int(self.config.get("hnsw_m") or 16),
					"hnsw_ef_construction": int(self.config.get("hnsw_ef_construction") or 64),
					"hnsw_ef_search": int(self.config.get("hnsw_ef_search") or 40),
				}

				distance_metric = self.config.get("distance_metric") or "cosine"
				hnsw_dist_method = self.PGVECTOR_DISTANCE_TO_OPS.get(distance_metric)
				if hnsw_dist_method:
					if use_halfvec:
						hnsw_dist_method = hnsw_dist_method.replace("vector_", "halfvec_", 1)
					hnsw_kwargs["hnsw_dist_method"] = hnsw_dist_method

				params["hnsw_kwargs"] = hnsw_kwargs
				if use_halfvec:
					params["use_halfvec"] = True

		params.update(self._get_database_params())
		# PGVectorStore.from_params does not accept sslmode; it is handled via
		# the SQLAlchemy URL used for direct pgvector-extension checks.
		params.pop("sslmode", None)
		return params

	def _get_database_params(self) -> dict[str, Any]:
		if self.connection_mode == "Site PostgreSQL":
			if frappe.conf.db_type != "postgres":
				frappe.throw(
					_(
						"Site PostgreSQL mode requires a PostgreSQL-backed Frappe site. "
						"Use External PostgreSQL for MariaDB-backed sites."
					)
				)
			return {
				"host": frappe.conf.db_host or "localhost",
				"port": int(frappe.conf.db_port or 5432),
				"database": frappe.conf.db_name,
				"user": frappe.conf.db_user,
				"password": frappe.conf.db_password,
			}

		params = {
			"host": self.config.get("host") or "localhost",
			"port": int(self.config.get("port") or 5432),
			"database": self.config.get("database"),
			"user": self.config.get("user"),
			"password": self.config.get("password"),
		}
		sslmode = self.config.get("sslmode")
		if sslmode:
			params["sslmode"] = sslmode
		return params

	def _get_sqlalchemy_url(self) -> str:
		params = self._get_database_params()
		sslmode = params.get("sslmode")
		url = (
			f"postgresql+psycopg://{params.get('user')}:{params.get('password') or ''}"
			f"@{params.get('host')}:{params.get('port')}/{params.get('database')}"
		)
		if sslmode:
			url += f"?sslmode={sslmode}"
		return url

	def _get_sql_table_name(self) -> str:
		# llama-index lowercases the table name; match it so regclass lookups, COUNT and DROP agree.
		return f"data_{self.table_name}".lower()

	def _get_existing_embedding_column_type(self) -> str | None:
		"""Return the embedding column type ("vector"/"halfvec") of an existing table.

		Returns None when the table does not exist, "unknown" when it cannot be inspected.
		"""
		try:
			engine = create_engine(self._get_sqlalchemy_url())
			with engine.begin() as conn:
				row = conn.execute(
					text(
						"SELECT format_type(a.atttypid, NULL) FROM pg_attribute a "
						"WHERE a.attrelid = to_regclass(:tbl) AND a.attname = 'embedding' "
						"AND NOT a.attisdropped"
					),
					{"tbl": f"public.{self._get_sql_table_name()}"},
				).fetchone()
			return row[0] if row and row[0] else None
		except Exception as exc:
			frappe.logger().warning(f"PGVector table inspection failed for {self.table_name}: {exc!s}")
			# Unknown: callers must not assume a new table (requesting halfvec
			# against an existing `vector` column would break queries).
			return "unknown"

	def _ensure_pgvector_extension(self) -> None:
		try:
			engine = create_engine(self._get_sqlalchemy_url())
			with engine.begin() as conn:
				conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
		except Exception as exc:
			# Plain sentence only: the driver text names the host, port and user.
			frappe.logger().warning(f"PGVector extension check failed: {type(exc).__name__}")
			frappe.throw(database_reason(exc) or DB_EXTENSION)

	def _build_chunk_metadata(self, chunk: dict[str, Any], chunk_id: str) -> dict[str, Any]:
		return {
			"site_name": frappe.local.site,
			"knowledge_source": self.knowledge_source,
			"input_id": chunk["input_id"],
			"input_type": chunk["input_type"],
			"chunk_id": chunk_id,
			"source_title": chunk.get("source_title"),
			"chunk_index": chunk.get("chunk_index"),
			"char_start": chunk.get("char_start"),
			"char_end": chunk.get("char_end"),
			**(chunk.get("metadata") or {}),
		}

	def _guard_filter_value(self, key: str, value: Any) -> None:
		"""The LlamaIndex PG adapter interpolates values into ``text()`` SQL.

		Quotes, backslashes and ``:name`` (a SQLAlchemy bind marker) would break out of
		the literal, so such string values are refused instead of being sent.
		"""
		if isinstance(value, str) and _UNSAFE_PG_VALUE.search(value):
			raise InvalidFilterError(
				f"Filter value for '{key}' contains characters pgvector filters cannot bind safely "
				"(single quote, backslash or ':name')"
			)

	def _mandatory_scope_pairs(self) -> list[tuple[str, Any]]:
		return [("site_name", frappe.local.site), ("knowledge_source", self.knowledge_source)]

	def _count_by_filters(
		self, extra_where: str = "", params: dict[str, Any] | None = None
	) -> tuple[int, int]:
		params = params or {}
		query = f"""
			SELECT COUNT(*) AS chunk_count,
			       COUNT(DISTINCT metadata_->>'input_id') AS input_count
			FROM {self._get_sql_table_name()}
			WHERE metadata_->>'site_name' = :site_name
			  AND metadata_->>'knowledge_source' = :knowledge_source
			  {extra_where}
		"""
		try:
			engine = create_engine(self._get_sqlalchemy_url())
			with engine.begin() as conn:
				row = conn.execute(
					text(query),
					{
						"site_name": frappe.local.site,
						"knowledge_source": self.knowledge_source,
						**params,
					},
				).fetchone()
				return (int(row[0] or 0), int(row[1] or 0))
		except Exception as exc:
			frappe.logger().warning(f"PGVector count failed for {self.knowledge_source}: {exc!s}")
			return (0, 0)

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		"""Add chunks; an existing chunk_id in this source is replaced, not duplicated."""
		if not chunks:
			return 0
		if not self._initialized:
			raise RuntimeError("Backend not initialized. Call initialize() first.")

		chunk_ids = [chunk["chunk_id"] for chunk in chunks if chunk.get("chunk_id")]
		if chunk_ids:
			from llama_index.core.vector_stores.types import ExactMatchFilter, MetadataFilters

			# The store has no unique key on node_id, so delete first, scoped to this site and source.
			self.vector_store.delete_nodes(
				node_ids=chunk_ids,
				filters=MetadataFilters(
					filters=[
						ExactMatchFilter(key="site_name", value=frappe.local.site),
						ExactMatchFilter(key="knowledge_source", value=self.knowledge_source),
					]
				),
			)
		return super().add_chunks(chunks)

	def delete_chunks(self, input_id: str) -> int:
		if not self._initialized:
			raise RuntimeError("Backend not initialized. Call initialize() first.")

		from llama_index.core.vector_stores.types import ExactMatchFilter, MetadataFilters

		count_before, _ = self._count_by_filters(
			extra_where="AND metadata_->>'input_id' = :input_id",
			params={"input_id": input_id},
		)
		filters = MetadataFilters(
			filters=[
				ExactMatchFilter(key="site_name", value=frappe.local.site),
				ExactMatchFilter(key="knowledge_source", value=self.knowledge_source),
				ExactMatchFilter(key="input_id", value=input_id),
			]
		)
		# delete_chunks must propagate failures: swallowing them here would
		# silently duplicate chunks on replay (ids are random, add_chunks is
		# append-only).
		self.vector_store.delete_nodes(filters=filters)
		return count_before

	def get_chunks(self, input_id: str, start: int = 0, limit: int = 20):
		from .chunk_listing import page_chunks, parse_json_metadata, to_result

		if not self._initialized:
			raise BackendNotInitializedError
		query = f"""
			SELECT node_id, text, metadata_
			FROM {self._get_sql_table_name()}
			WHERE metadata_->>'site_name' = :site_name
			  AND metadata_->>'knowledge_source' = :knowledge_source
			  AND metadata_->>'input_id' = :input_id
		"""  # noqa: S608 - table name comes from validated config; values are bound
		params = {
			"site_name": frappe.local.site,
			"knowledge_source": self.knowledge_source,
			"input_id": input_id,
		}
		engine = create_engine(self._get_sqlalchemy_url())
		with engine.begin() as conn:
			rows = conn.execute(text(query), params).fetchall()
		chunks = []
		for node_id, body, meta in rows:
			meta = parse_json_metadata(meta)
			chunks.append(to_result(meta.get("chunk_id") or node_id, body, meta, meta.get("source_title")))
		return page_chunks(chunks, start, limit)

	def clear(self) -> None:
		if not self._initialized:
			raise RuntimeError("Backend not initialized. Call initialize() first.")

		from llama_index.core.vector_stores.types import ExactMatchFilter, MetadataFilters

		filters = MetadataFilters(
			filters=[
				ExactMatchFilter(key="site_name", value=frappe.local.site),
				ExactMatchFilter(key="knowledge_source", value=self.knowledge_source),
			]
		)
		# Refuse a dimension change on a shared table before anything is deleted, so a refusal
		# never leaves this source emptied with no way forward.
		rebuild = self._dimension_rebuild_needed()
		try:
			self.vector_store.delete_nodes(filters=filters)
		except Exception as exc:
			frappe.logger().warning(f"PGVector clear error for {self.knowledge_source}: {exc!s}")
			raise
		if rebuild:
			self._rebuild_table()

	def _existing_table_dimension(self) -> int | None:
		"""Dimension of the existing embedding column (atttypmod), None if no table or unknown."""
		try:
			engine = create_engine(self._get_sqlalchemy_url())
			with engine.begin() as conn:
				row = conn.execute(
					text(
						"SELECT a.atttypmod FROM pg_attribute a "
						"WHERE a.attrelid = to_regclass(:tbl) AND a.attname = 'embedding' "
						"AND NOT a.attisdropped"
					),
					{"tbl": f"public.{self._get_sql_table_name()}"},
				).fetchone()
			return int(row[0]) if row and row[0] and int(row[0]) > 0 else None
		except Exception as exc:
			frappe.logger().warning(f"PGVector dimension check failed for {self.table_name}: {exc!s}")
			return None

	def _dimension_rebuild_needed(self) -> bool:
		"""True when the table's vector width differs from the configured one.

		Throws when the table is shared with rows of other sites or sources: those cannot be
		re-embedded here, so the table must not be dropped.
		"""
		live_dim = self._existing_table_dimension()
		if live_dim is None or live_dim == self.dimension:
			return False
		engine = create_engine(self._get_sqlalchemy_url())
		try:
			with engine.begin() as conn:
				others = conn.execute(
					text(  # noqa: S608 - table name comes from validated config; values are bound
						f'SELECT COUNT(*) FROM "{self._get_sql_table_name()}" WHERE '
						"COALESCE(metadata_->>'site_name' = :site AND metadata_->>'knowledge_source' = :src, false) = false"
					),
					{"site": frappe.local.site, "src": self.knowledge_source},
				).scalar() or 0
		finally:
			engine.dispose()
		if others:
			frappe.throw(
				_(
					"The table {0} stores {1}-dimension vectors and is shared with other sources, "
					"so it cannot change to {2}. Use a different table name for this source."
				).format(self.table_name, live_dim, self.dimension)
			)
		return True

	def _rebuild_table(self) -> None:
		"""Drop the (now source-empty) table under a lock and recreate the vector store at the new width."""
		engine = create_engine(self._get_sqlalchemy_url())
		table = self._get_sql_table_name()
		try:
			with engine.begin() as conn:
				conn.execute(text(f'LOCK TABLE "{table}" IN ACCESS EXCLUSIVE MODE'))
				if conn.execute(text(f'SELECT COUNT(*) FROM "{table}"')).scalar():
					frappe.throw(
						_("The table {0} gained rows from another source while changing its dimension.").format(
							self.table_name
						)
					)
				conn.execute(text(f'DROP TABLE IF EXISTS "{table}"'))
		finally:
			engine.dispose()
		self.vector_store = self._create_vector_store()
		from llama_index.core import StorageContext

		self.storage_context = StorageContext.from_defaults(vector_store=self.vector_store)

	def get_stats(self) -> dict[str, Any]:
		chunk_count, input_count = self._count_by_filters()
		return {
			"backend_type": "pgvector",
			"knowledge_source": self.knowledge_source,
			"table_name": self.table_name,
			"initialized": self._initialized,
			"vector_dimension": self.dimension,
			"chunk_count": chunk_count,
			"input_count": input_count,
			"size_bytes": 0,
		}

	def supports_hybrid_search(self) -> bool:
		return bool(self.config.get("hybrid_search"))
