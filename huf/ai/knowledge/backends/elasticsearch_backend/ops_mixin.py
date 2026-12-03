"""Write and search paths for the search-engine backends."""

import hashlib
import uuid
from typing import Any

import frappe

from huf.ai.knowledge.filters import FilterSpec, check_supported, combine_scope

from .. import BackendNotInitializedError, ChunkResult
from .helpers import CANDIDATE_FACTOR, TEXT_FIELD, VECTOR_FIELD, _mask, rrf_fuse, spec_to_query


class SearchEngineOpsMixin:
	# ------------------------------------------------------------------
	# Write path
	# ------------------------------------------------------------------
	def _doc_id(self, chunk_id: str) -> str:
		"""Per-tenant document id so a shared index never lets chunk ids collide."""
		raw = f"huf:{frappe.local.site}:{self.knowledge_source}:{chunk_id}"
		return hashlib.sha1(raw.encode("utf-8")).hexdigest()  # noqa: S324 - id, not security

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		if not chunks:
			return 0
		if not self._initialized:
			raise BackendNotInitializedError

		from huf.ai.knowledge.embedding import get_embeddings, resolve_embedding_config

		embed_config = resolve_embedding_config(self.knowledge_source)
		embeddings = get_embeddings(
			texts=[c["text"] for c in chunks],
			model=embed_config["model"],
			api_key=embed_config.get("api_key"),
			api_base=embed_config.get("api_base"),
		)
		actions = []
		for chunk, embedding in zip(chunks, embeddings, strict=True):
			chunk_id = chunk.get("chunk_id") or str(uuid.uuid4())
			actions.append(
				{
					"_index": self.index_name,
					"_id": self._doc_id(chunk_id),
					"_source": {
						"site_name": frappe.local.site,
						"knowledge_source": self.knowledge_source,
						"input_id": chunk["input_id"],
						"input_type": chunk["input_type"],
						"chunk_id": chunk_id,
						"source_title": chunk.get("source_title"),
						"chunk_index": chunk.get("chunk_index"),
						"char_start": chunk.get("char_start"),
						"char_end": chunk.get("char_end"),
						TEXT_FIELD: chunk["text"],
						VECTOR_FIELD: list(embedding),
						"metadata": dict(chunk.get("metadata") or {}),
					},
				}
			)
		self._bulk(actions)
		return len(chunks)

	def delete_chunks(self, input_id: str) -> int:
		if not self._initialized:
			raise BackendNotInitializedError
		try:
			return self._raw_delete_by_query(self._scope_query(input_id))
		except Exception as exc:
			frappe.logger().warning(
				f"{self._label} delete_chunks error for {input_id}: {_mask(str(exc), *self._secrets())}"
			)
			raise  # swallowing would let a re-index append duplicates

	def clear(self) -> None:
		if not self._initialized:
			raise BackendNotInitializedError
		try:
			# Scoped delete: never drop an index that other sources/sites may share.
			self._raw_delete_by_query(self._scope_query())
		except Exception as exc:
			frappe.logger().warning(
				f"{self._label} clear error for {self.knowledge_source}: {_mask(str(exc), *self._secrets())}"
			)
			raise

	# ------------------------------------------------------------------
	# Search
	# ------------------------------------------------------------------
	def search(self, query: str, top_k: int = 5, filters: dict[str, Any] | None = None) -> list[ChunkResult]:
		spec = FilterSpec.parse(filters)
		check_supported(spec, self.filter_capabilities(), type(self).__name__)
		return self._search_spec(query, top_k, spec)

	def search_with_filter(self, query: str, top_k: int = 5, spec: Any = None, scope: Any = None):
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		return self._search_spec(query, top_k, combined)

	def _user_filter(self, spec: FilterSpec) -> dict | None:
		return None if spec.is_empty else spec_to_query(spec.root)

	def _search_spec(self, query: str, top_k: int, spec: FilterSpec) -> list[ChunkResult]:
		if not query or not query.strip():
			return []
		if not self._initialized:
			raise BackendNotInitializedError
		top_k = max(int(top_k), 0)
		if not top_k:
			return []
		flt = self._scope_query(user_filter=self._user_filter(spec))
		fetch = top_k if self.search_mode != "hybrid" else top_k * CANDIDATE_FACTOR
		rankings: list[list[dict]] = []
		if self.search_mode in ("vector", "hybrid"):
			rankings.append(self._knn_search(self._embed_query(query), fetch, flt))
		if self.search_mode in ("lexical", "hybrid"):
			rankings.append(self._lexical_search(query, fetch, flt))

		if self.search_mode == "hybrid":
			return self._fuse(rankings, top_k)
		return [self._hit_to_result(h, h.get("_score") or 0.0) for h in rankings[0][:top_k]]

	def _embed_query(self, query: str) -> list[float]:
		from huf.ai.knowledge.embedding import get_embedding, resolve_embedding_config

		embed_config = resolve_embedding_config(self.knowledge_source)
		return get_embedding(
			text=query,
			model=embed_config["model"],
			api_key=embed_config.get("api_key"),
			api_base=embed_config.get("api_base"),
		)

	def _lexical_search(self, query: str, k: int, flt: dict) -> list[dict]:
		body = {
			"size": k,
			"_source": {"excludes": [VECTOR_FIELD]},
			"query": {"bool": {"filter": flt["bool"]["filter"], "must": [{"match": {TEXT_FIELD: query}}]}},
		}
		return self._raw_search(body)["hits"]["hits"]

	def _fuse(self, rankings: list[list[dict]], top_k: int) -> list[ChunkResult]:
		by_id: dict[str, dict] = {}
		for ranking in rankings:
			for hit in ranking:
				by_id.setdefault(hit["_id"], hit)
		scores = rrf_fuse([[h["_id"] for h in r] for r in rankings])
		ordered = sorted(scores, key=lambda i: (-scores[i], by_id[i]["_source"].get("chunk_id") or ""))
		return [self._hit_to_result(by_id[i], scores[i]) for i in ordered[:top_k]]

	def _hit_to_result(self, hit: dict, score: float) -> ChunkResult:
		src = hit.get("_source") or {}
		metadata = dict(src.get("metadata") or {})
		metadata["input_id"] = src.get("input_id")
		metadata["input_type"] = src.get("input_type")
		for key in ("chunk_index", "char_start", "char_end"):
			if src.get(key) is not None:
				metadata[key] = src[key]
		return ChunkResult(
			chunk_id=src.get("chunk_id") or hit.get("_id", ""),
			text=src.get(TEXT_FIELD) or "",
			title=src.get("source_title"),
			score=float(score),
			source=src.get("input_id"),
			metadata=metadata,
			score_kind=self.score_kind,
		)
