"""Constants and filter/ranking helpers for the search-engine backends."""

import re
from typing import Any


from huf.ai.knowledge.filters import (
	FilterCapabilities,
	Leaf,
	UnsupportedFilterError,
)

BACKEND_MODES = ("vector", "lexical", "hybrid")
SCORE_KIND = {"vector": "cosine", "lexical": "bm25", "hybrid": "rrf"}
RRF_K = 60
CANDIDATE_FACTOR = 4
MAX_LISTED = 10000
VALID_INDEX_NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,254}$")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# Fields stored at the top level of the document; everything else lives under ``metadata.``.
TOP_FIELDS = frozenset(
	{
		"site_name",
		"knowledge_source",
		"input_id",
		"input_type",
		"chunk_id",
		"source_title",
		"chunk_index",
		"char_start",
		"char_end",
	}
)
VECTOR_FIELD = "embedding"
TEXT_FIELD = "text"
OPERATORS = frozenset({"eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "between"})
CAPABILITIES = FilterCapabilities(
	operators=OPERATORS, supports_or=True, supports_not=True, typed_numeric=True
)


def sanitize_index_name(raw: str) -> str:
	"""Reduce arbitrary text to the lowercase index-name charset ``[a-z0-9_-]``."""
	return re.sub(r"[^a-z0-9_-]", "_", (raw or "").lower())[:255]


def _mask(message: str, *secrets: str | None) -> str:
	for secret in secrets:
		if secret:
			message = message.replace(secret, "***")
	return message


def _field_path(field: str) -> str:
	return field if field in TOP_FIELDS else f"metadata.{field}"


def _leaf_query(leaf: Leaf) -> dict:
	"""Translate one typed filter leaf to Elasticsearch/OpenSearch query DSL."""
	op, value = leaf.op, leaf.value
	values = value if isinstance(value, tuple) else (value,)
	if any(v is None for v in values):
		raise UnsupportedFilterError("Search engine backends do not support null filter values")
	path = _field_path(leaf.field)
	if op == "eq":
		return {"term": {path: value}}
	if op == "ne":
		return {"bool": {"must_not": [{"term": {path: value}}]}}
	if op == "in":
		return {"terms": {path: list(value)}}
	if op == "nin":
		return {"bool": {"must_not": [{"terms": {path: list(value)}}]}}
	if op in ("gt", "gte", "lt", "lte", "between"):
		for v in values:
			if isinstance(v, bool):
				raise UnsupportedFilterError("Range filters do not accept booleans")
			if isinstance(v, str):
				raise UnsupportedFilterError(
					f"Range filters require numeric values (got text for '{leaf.field}')"
				)
		if op == "between":
			return {"range": {path: {"gte": value[0], "lte": value[1]}}}
		return {"range": {path: {op: value}}}
	raise UnsupportedFilterError(f"Search engine backends do not support filter operator '{op}'")


def spec_to_query(node: Any) -> dict:
	"""Translate a typed filter AST node to a bool query. Groups stay nested."""
	if isinstance(node, Leaf):
		return _leaf_query(node)
	children = [spec_to_query(c) for c in node.children]
	if node.kind == "and":
		return {"bool": {"filter": children}}
	if node.kind == "or":
		return {"bool": {"should": children, "minimum_should_match": 1}}
	if node.kind == "not":
		return {"bool": {"must_not": children}}
	raise UnsupportedFilterError(f"Unknown filter group '{node.kind}'")


def rrf_fuse(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
	"""Reciprocal-rank fusion: ``sum(1 / (k + rank))`` over every ranked list."""
	scores: dict[str, float] = {}
	for ranking in rankings:
		for rank, key in enumerate(ranking, start=1):
			scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
	return scores
