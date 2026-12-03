"""List the vectors that match a metadata filter, without a zero query vector."""

from typing import Any


def filtered_nodes(vector_store: Any, filters: Any, limit: int, dimension: int) -> list:
	"""Like ``vector_store.get_nodes`` but queries with a non-zero vector.

	The adapter queries with all zeros. A cosine score for a zero vector is undefined: the service
	can reject it and the local emulator answers ``score: null``, which fails response parsing.
	"""
	from llama_index.core.vector_stores.utils import metadata_dict_to_node
	from llama_index.vector_stores.pinecone.base import _to_pinecone_filter

	response = vector_store._pinecone_index.query(
		top_k=limit,
		vector=[1.0] * int(dimension),
		namespace=vector_store.namespace,
		filter=_to_pinecone_filter(filters),
		include_values=False,
		include_metadata=True,
	)
	return [metadata_dict_to_node(match.metadata) for match in response.matches]
