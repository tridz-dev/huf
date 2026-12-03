"""SQLite-vec backend for semantic vector search."""

import json
import os
try:
    import pysqlite3 as sqlite3
except ImportError:
    import sqlite3
import uuid
from contextlib import contextmanager
from typing import Any, Optional

import frappe
from frappe import _
from frappe.utils import get_files_path

from . import ChunkResult, KnowledgeBackend
from huf.ai.knowledge.ranking.fts_query import build_fts_query
from huf.ai.knowledge.ranking.hybrid_fusion import (
	KEYWORD_RRF_WEIGHT,
	VECTOR_RRF_WEIGHT,
	fuse_rows,
	keyword_gate_open,
	similarity_from_distance,
)

from huf.ai.knowledge.filters import (
	SQLITE_CAPABILITIES,
	FilterSpec,
	check_supported,
	combine_scope,
	compile_sqlite,
)

CANDIDATES = 100


def check_sqlite_vec_available() -> bool:
	"""Check if sqlite-vec extension can be loaded (pysqlite3 or Python with loadable extensions)."""
	try:
		import sqlite_vec  # type: ignore

		conn = sqlite3.connect(":memory:")
		if not hasattr(conn, "enable_load_extension"):
			conn.close()
			return False
		conn.enable_load_extension(True)
		conn.load_extension(sqlite_vec.loadable_path())
		conn.close()
		return True
	except Exception:
		return False


class SQLiteHybridBackend(KnowledgeBackend):
	"""SQLite backend: sqlite-vec vector order, plus FTS5 keyword fusion only for identifier-shaped questions."""

	SCHEMA = """
	CREATE TABLE IF NOT EXISTS chunks (
		chunk_id TEXT PRIMARY KEY,
		input_id TEXT NOT NULL,
		input_type TEXT NOT NULL,
		source_title TEXT,
		chunk_index INTEGER NOT NULL,
		text TEXT NOT NULL,
		char_start INTEGER,
		char_end INTEGER,
		metadata TEXT,
		created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
	);

	CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(
		embedding FLOAT[{dimension}]
	);

	CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
		text,
		source_title,
		content='chunks',
		content_rowid='rowid',
		tokenize='porter unicode61'
	);

	CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
		INSERT INTO chunks_fts(rowid, text, source_title)
		VALUES (new.rowid, new.text, new.source_title);
	END;

	CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
		INSERT INTO chunks_fts(chunks_fts, rowid, text, source_title)
		VALUES ('delete', old.rowid, old.text, old.source_title);
	END;

	CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
		INSERT INTO chunks_fts(chunks_fts, rowid, text, source_title)
		VALUES ('delete', old.rowid, old.text, old.source_title);
		INSERT INTO chunks_fts(rowid, text, source_title)
		VALUES (new.rowid, new.text, new.source_title);
	END;

	CREATE INDEX IF NOT EXISTS idx_chunks_input_id ON chunks(input_id);
	"""

	PRAGMAS = {
		"journal_mode": "WAL",
		"synchronous": "NORMAL",
		"cache_size": -64000,
		"temp_store": "MEMORY",
	}

	def __init__(self):
		self.knowledge_source = None
		self.db_path = None
		self.dimension = 1536
		self._config = {}

	def initialize(self, knowledge_source: str, config: dict[str, Any]) -> None:
		self.knowledge_source = knowledge_source
		self._config = config
		self.dimension = int(config.get("vector_dimension") or 1536)

		files_path = get_files_path(is_private=True)
		knowledge_dir = os.path.join(files_path, "knowledge")
		os.makedirs(knowledge_dir, exist_ok=True)

		safe_name = frappe.scrub(knowledge_source)
		self.db_path = os.path.join(knowledge_dir, f"{safe_name}.sqlite3")

		with self._get_connection() as conn:
			conn.executescript(self.SCHEMA.format(dimension=self.dimension))

	@contextmanager
	def _get_connection(self, readonly: bool = False):
		mode = "ro" if readonly else "rwc"
		uri = f"file:{self.db_path}?mode={mode}"
		conn = sqlite3.connect(uri, uri=True)
		conn.row_factory = sqlite3.Row

		try:
			for pragma, value in self.PRAGMAS.items():
				if isinstance(value, str):
					conn.execute(f"PRAGMA {pragma} = '{value}'")
				else:
					conn.execute(f"PRAGMA {pragma} = {value}")

			self._load_sqlite_vec(conn)
			yield conn

			if not readonly:
				conn.commit()
		except Exception:
			if not readonly:
				conn.rollback()
			raise
		finally:
			conn.close()

	def _load_sqlite_vec(self, conn: sqlite3.Connection) -> None:
		"""Load sqlite-vec extension for a connection."""
		try:
			import sqlite_vec  # type: ignore

			# sqlite_vec.load() does not enable extension loading itself (Python's default is off), so
			# without this every connection failed with 'not authorized'.
			conn.enable_load_extension(True)
			try:
				sqlite_vec.load(conn)
			finally:
				conn.enable_load_extension(False)
		except ImportError:
			frappe.throw(
				_("sqlite-vec package is required for sqlite_vec knowledge type. "
				  "Install it with: pip install sqlite-vec pysqlite3-binary")
			)
		except AttributeError as exc:
			if "load_extension" in str(exc) or "enable_load_extension" in str(exc):
				frappe.throw(
					_("Python's sqlite3 module does not support loadable extensions. "
					  "Install pysqlite3-binary: pip install pysqlite3-binary. "
					  "Or use sqlite_fts for keyword search without this requirement.")
				)
			raise
		except Exception as exc:
			frappe.throw(_("Failed to load sqlite-vec extension: {0}").format(exc))

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		if not chunks:
			return 0

		embedding_model = self._config.get("embedding_model")
		if not embedding_model:
			frappe.throw("Embedding model is required for sqlite_vec backend")

		from huf.ai.knowledge.embedding import get_embeddings, resolve_embedding_config

		texts = [chunk["text"] for chunk in chunks]
		embed_config = resolve_embedding_config(self.knowledge_source)
		embeddings = get_embeddings(
			texts=texts,
			model=embed_config["model"],
			api_key=embed_config.get("api_key"),
			api_base=embed_config.get("api_base"),
			dimensions=embed_config.get("dimensions"),
		)

		with self._get_connection() as conn:
			cursor = conn.cursor()

			for chunk, embedding in zip(chunks, embeddings):
				chunk_id = chunk.get("chunk_id") or str(uuid.uuid4())
				metadata = json.dumps(chunk.get("metadata", {}))

				existing_row = cursor.execute(
					"SELECT rowid FROM chunks WHERE chunk_id = ?",
					(chunk_id,),
				).fetchone()
				if existing_row:
					cursor.execute("DELETE FROM chunks_vec WHERE rowid = ?", (existing_row["rowid"],))

				cursor.execute(
					"""
					INSERT OR REPLACE INTO chunks
					(chunk_id, input_id, input_type, source_title, chunk_index,
					 text, char_start, char_end, metadata)
					VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
					""",
					(
						chunk_id,
						chunk["input_id"],
						chunk["input_type"],
						chunk.get("source_title"),
						chunk["chunk_index"],
						chunk["text"],
						chunk.get("char_start"),
						chunk.get("char_end"),
						metadata,
					),
				)

				chunk_rowid = cursor.execute(
					"SELECT rowid FROM chunks WHERE chunk_id = ?",
					(chunk_id,),
				).fetchone()["rowid"]
				cursor.execute(
					"INSERT INTO chunks_vec(rowid, embedding) VALUES (?, ?)",
					(chunk_rowid, json.dumps(embedding)),
				)

		return len(chunks)

	def delete_chunks(self, input_id: str) -> int:
		with self._get_connection() as conn:
			rows = conn.execute("SELECT rowid FROM chunks WHERE input_id = ?", (input_id,)).fetchall()
			for row in rows:
				conn.execute("DELETE FROM chunks_vec WHERE rowid = ?", (row["rowid"],))

			cursor = conn.execute("DELETE FROM chunks WHERE input_id = ?", (input_id,))
			return cursor.rowcount

	def _escape_fts_query(self, query: str):
		return build_fts_query(query)

	def filter_capabilities(self):
		return SQLITE_CAPABILITIES

	def supports_hybrid_search(self) -> bool:
		return True

	def search_with_filter(self, query: str, top_k: int = 5, spec: Any = None, scope: Any = None):
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		return self._search_spec(query, top_k, combined)

	def search(
		self,
		query: str,
		top_k: int = 5,
		filters: dict[str, Any] | None = None,
	) -> list[ChunkResult]:
		return self._search_spec(query, top_k, FilterSpec.parse(filters))

	def _search_spec(self, query: str, top_k: int, spec: FilterSpec) -> list[ChunkResult]:
		if not query or not query.strip():
			return []

		from huf.ai.knowledge.embedding import get_embedding, resolve_embedding_config

		embed_config = resolve_embedding_config(self.knowledge_source)
		query_embedding = get_embedding(
			text=query,
			model=embed_config["model"],
			api_key=embed_config.get("api_key"),
			api_base=embed_config.get("api_base"),
			dimensions=embed_config.get("dimensions"),
		)

		join_sql, where_sql, filter_values = self._filter_sql(spec)
		# The keyword leg only runs when the question carries an identifier-shaped token (see
		# ranking.hybrid_fusion); everyday-language questions keep the pure vector order.
		fts_query = self._escape_fts_query(query) if keyword_gate_open(query) else None

		with self._get_connection(readonly=True) as conn:
			vec_rows = conn.execute(
				f"""
				SELECT v.rowid AS rowid, v.distance AS distance
				FROM chunks_vec v {join_sql}
				WHERE v.embedding MATCH ? AND k = {CANDIDATES} {where_sql}
				ORDER BY v.distance ASC
				""",
				[json.dumps(query_embedding), *filter_values],
			).fetchall()
			kw_ids: list[int] = []
			if fts_query is not None:
				# ORDER BY before LIMIT: keep the best BM25 matches, not an arbitrary 100.
				kw_ids = [
					r["rowid"]
					for r in conn.execute(
						f"""
						SELECT f.rowid AS rowid, bm25(chunks_fts, 1.0, 0.75) AS bm25_score
						FROM chunks_fts f {join_sql.replace("v.rowid", "f.rowid")}
						WHERE f.chunks_fts MATCH ? {where_sql}
						ORDER BY bm25_score ASC
						LIMIT {CANDIDATES}
						""",
						[fts_query, *filter_values],
					).fetchall()
				]
			distances = {r["rowid"]: r["distance"] for r in vec_rows}
			order = fuse_rows(list(distances), kw_ids, use_keyword=fts_query is not None)[:top_k]
			distances.update(self._distances_for(conn, query_embedding, [r for r in order if r not in distances]))
			return self._chunk_results(conn, order, distances)

	@staticmethod
	def _filter_sql(spec):
		"""(join, extra where, values). The compiled filter is applied inside both candidate queries."""
		filter_sql, values = compile_sqlite(spec if isinstance(spec, FilterSpec) else FilterSpec.parse(spec))
		if not filter_sql:
			return "", "", []
		return "JOIN chunks c ON c.rowid = v.rowid", " AND " + filter_sql, list(values)

	@staticmethod
	def _distances_for(conn, query_embedding, rowids: list[int]) -> dict[int, float]:
		"""Vector distance for keyword-only hits that fell outside the vector candidates."""
		out: dict[int, float] = {}
		for rid in rowids:
			row = conn.execute(
				"SELECT vec_distance_L2(embedding, ?) AS d FROM chunks_vec WHERE rowid = ?",
				(json.dumps(query_embedding), rid),
			).fetchone()
			if row is not None:
				out[rid] = row["d"]
		return out

	@staticmethod
	def _chunk_results(conn, order: list[int], distances: dict[int, float]) -> list[ChunkResult]:
		results: list[ChunkResult] = []
		for rid in order:
			row = conn.execute(
				"SELECT chunk_id, text, source_title, input_id, metadata FROM chunks WHERE rowid = ?", (rid,)
			).fetchone()
			if row is None:
				continue
			metadata: dict[str, Any] = {}
			if row["metadata"]:
				try:
					metadata = json.loads(row["metadata"])
				except json.JSONDecodeError:
					pass
			metadata["input_id"] = row["input_id"]
			# score is the vector similarity so the UI min-score slider means what it says; the
			# fusion only decides the order.
			results.append(
				ChunkResult(
					chunk_id=row["chunk_id"],
					text=row["text"],
					title=row["source_title"],
					score=similarity_from_distance(distances.get(rid)),
					source=row["input_id"],
					metadata=metadata,
				)
			)
		return results

	def get_chunks(self, input_id: str, start: int = 0, limit: int = 20):
		from .chunk_listing import sql_chunks

		with self._get_connection(readonly=True) as conn:
			return sql_chunks(conn, input_id, start, limit)

	def clear(self) -> None:
		with self._get_connection() as conn:
			conn.execute("DELETE FROM chunks_vec")
			conn.execute("DELETE FROM chunks")
			conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild')")

	def destroy(self) -> None:
		"""Delete the SQLite file(s) including WAL/SHM side files."""
		from huf.ai.knowledge.sources.storage_cleanup import remove_sqlite_files

		remove_sqlite_files(self.db_path)


	def get_stats(self) -> dict[str, Any]:
		stats = {
			"chunk_count": 0,
			"input_count": 0,
			"size_bytes": 0,
		}

		if not self.db_path or not os.path.exists(self.db_path):
			return stats

		stats["size_bytes"] = os.path.getsize(self.db_path)

		with self._get_connection(readonly=True) as conn:
			stats["chunk_count"] = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
			stats["input_count"] = conn.execute("SELECT COUNT(DISTINCT input_id) FROM chunks").fetchone()[0]

		return stats
