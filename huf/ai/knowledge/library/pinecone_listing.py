"""List the vectors that match a metadata filter, without a zero query vector."""

from typing import Any


def _filtered_matches(vector_store: Any, filters: Any, limit: int, dimension: int) -> list:
	from llama_index.vector_stores.pinecone.base import _to_pinecone_filter

	response = vector_store._pinecone_index.query(
		top_k=limit,
		vector=[1.0] * int(dimension),
		namespace=vector_store.namespace,
		filter=_to_pinecone_filter(filters),
		include_values=False,
		include_metadata=True,
	)
	return list(response.matches)


def filtered_ids(vector_store: Any, filters: Any, limit: int, dimension: int) -> list[str]:
	"""Ids of the vectors that match a metadata filter (same non-zero query as ``filtered_nodes``).

	Pinecone serverless and starter indexes reject ``delete(filter=...)`` (HTTP 400), so deletes by
	metadata go through this listing and then ``delete(ids=...)``.
	"""
	return [match.id for match in _filtered_matches(vector_store, filters, limit, dimension)]


def filtered_nodes(vector_store: Any, filters: Any, limit: int, dimension: int) -> list:
	"""Like ``vector_store.get_nodes`` but queries with a non-zero vector.

	The adapter queries with all zeros. A cosine score for a zero vector is undefined: the service
	can reject it and the local emulator answers ``score: null``, which fails response parsing.
	"""
	from llama_index.core.vector_stores.utils import metadata_dict_to_node

	return [metadata_dict_to_node(match.metadata) for match in _filtered_matches(vector_store, filters, limit, dimension)]
