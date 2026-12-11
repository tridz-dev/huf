# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""OpenSearch backend (k-NN plugin, Lucene or Faiss engine).

Shares the tenant-scoped implementation with the Elasticsearch backend (see
``elasticsearch_backend``); only the client library, the index mapping
(``knn_vector`` + ``index.knn``) and the kNN query dialect differ. Search modes,
filter capabilities, scope isolation and ``score_kind`` are identical. Hybrid mode
fuses kNN and BM25 client-side with reciprocal-rank fusion so it does not depend
on OpenSearch's search-pipeline plugin. Only client usage is involved: the
OpenSearch server is Apache 2.0 licensed, unlike Elasticsearch.
"""

from typing import Any

import frappe
from frappe import _
from frappe.utils import get_files_path

from .elasticsearch_backend import TEXT_FIELD, VECTOR_FIELD, SearchEngineBackend

try:
	import opensearchpy
	from opensearchpy import helpers as os_helpers

	OS_DEPS_AVAILABLE = True
except ImportError:
	OS_DEPS_AVAILABLE = False

ENGINES = ("lucene", "faiss")


class OpenSearchBackend(SearchEngineBackend):
	"""OpenSearch 2.x k-NN backend."""

	_backend_type = "opensearch"
	_prefix = "opensearch"
	_label = "OpenSearch"
	_auth_types = ("none", "basic")
	_default_url = "http://localhost:9201"

	def __init__(self):
		super().__init__()
		self.engine = "lucene"

	@classmethod
	def _extra_schema(cls) -> list[dict[str, Any]]:
		return [
			{
				"key": "opensearch_engine",
				"label": "k-NN Engine",
				"type": "select",
				"default": "lucene",
				"options": list(ENGINES),
				"help_text": "Lucene supports up to 1024 dimensions on older clusters; use faiss for larger vectors.",
			}
		]

	def _check_dependencies(self) -> None:
		if not OS_DEPS_AVAILABLE:
			frappe.throw(
				_(
					"opensearch-py is required for opensearch knowledge sources. "
					"Install it with: pip install 'opensearch-py>=2.4,<4' (or the huf extra: pip install 'huf[search-engines]')"
				)
			)

	def _validate_config(self) -> None:
		super()._validate_config()
		self.engine = str(self._cfg("engine", "lucene")).strip()
		if self.engine not in ENGINES:
			frappe.throw(_("OpenSearch k-NN engine must be one of: {0}").format(", ".join(ENGINES)))

	def _create_client(self) -> Any:
		kwargs: dict[str, Any] = {
			"hosts": [self.url],
			"use_ssl": self.url.startswith("https"),
			"verify_certs": self.verify_tls,
			"ssl_show_warn": self.verify_tls,
		}
		if self.ca_certs:
			kwargs["ca_certs"] = self.ca_certs
		if self.auth == "basic":
			kwargs["http_auth"] = (self.username, self.password)
		return opensearchpy.OpenSearch(**kwargs)

	def _index_body(self) -> dict:
		return {
			"settings": {"index": {"knn": True}},
			"mappings": {
				"dynamic_templates": self._DYNAMIC_TEMPLATES,
				"properties": {
					**self._mapping_properties(),
					VECTOR_FIELD: {
						"type": "knn_vector",
						"dimension": self.dimension,
						"method": {
							"name": "hnsw",
							"space_type": "cosinesimil",
							"engine": self.engine,
						},
					},
				},
			},
		}

	def _index_exists(self) -> bool:
		return bool(self.client.indices.exists(index=self.index_name))

	def _create_index(self) -> bool:
		"""True only if this call created the index (False when another worker won the race)."""
		try:
			self.client.indices.create(index=self.index_name, body=self._index_body())
		except opensearchpy.RequestError as exc:  # lost a creation race with another worker
			if "resource_already_exists" not in str(exc):
				raise
			return False
		return True

	def _existing_dimension(self) -> int:
		try:
			mapping = self.client.indices.get_mapping(index=self.index_name)
			props = next(iter(mapping.values()))["mappings"]["properties"]
			return int(props[VECTOR_FIELD].get("dimension") or 0)
		except Exception:
			return 0

	def _ping(self) -> None:
		self.client.info()

	def _knn_search(self, vector: list[float], k: int, flt: dict) -> list[dict]:
		# k is the per-shard candidate pool: approximate HNSW with a small k can miss the true
		# nearest neighbours (seen with k=3 on the Lucene engine), so over-fetch and cut by size.
		candidates = max(k * 5, 50)
		body = {
			"size": k,
			"_source": {"excludes": [VECTOR_FIELD]},
			"query": {"knn": {VECTOR_FIELD: {"vector": vector, "k": candidates, "filter": flt}}},
		}
		return self.client.search(index=self.index_name, body=body)["hits"]["hits"]

	def _raw_search(self, body: dict) -> dict:
		return self.client.search(index=self.index_name, body=body)

	def _raw_count(self, query: dict) -> int:
		return self.client.count(index=self.index_name, body={"query": query})["count"]

	def _raw_delete_by_query(self, query: dict) -> int:
		response = self.client.delete_by_query(
			index=self.index_name, body={"query": query}, refresh=True, conflicts="proceed"
		)
		return int(response.get("deleted", 0))

	def _bulk(self, actions: list[dict]) -> int:
		ok, _errors = os_helpers.bulk(self.client, actions, refresh=True, raise_on_error=True)
		return ok


__all__ = ["TEXT_FIELD", "OpenSearchBackend"]
