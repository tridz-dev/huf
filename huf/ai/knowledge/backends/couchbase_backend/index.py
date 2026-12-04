# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Collection and vector search index management for the Couchbase backend.

All helpers take a connected ``Cluster`` and the validated ``CouchbaseSettings``. Names are
validated against a strict pattern before they reach a statement, so the quoted identifiers
below cannot be broken out of.
"""

import time
from typing import Any

from .config import CouchbaseSettings

# A collection that was just created is not visible to the query service right away.
KEYSPACE_WAIT_S = 30
KEYSPACE_POLL_S = 0.5
# A new search index is queryable only once the search service has planned its partitions.
INDEX_READY_WAIT_S = 30

TEXT_FIELD = "text"
VECTOR_FIELD = "embedding"
METADATA_FIELD = "metadata"


def index_definition(settings: CouchbaseSettings) -> dict[str, Any]:
	"""Search index definition: vector + text fields, keyword-analysed metadata for exact filters."""
	type_name = f"{settings.scope}.{settings.collection}"
	return {
		"type": "fulltext-index",
		"name": f"{settings.bucket}.{settings.scope}.{settings.index_name}",
		"sourceType": "gocbcore",
		"sourceName": settings.bucket,
		"planParams": {"maxPartitionsPerPIndex": 1024, "indexPartitions": 1},
		"params": {
			"doc_config": {
				"docid_prefix_delim": "",
				"docid_regexp": "",
				"mode": "scope.collection.type_field",
				"type_field": "type",
			},
			"mapping": {
				"analysis": {},
				"default_analyzer": "standard",
				"default_datetime_parser": "dateTimeOptional",
				"default_field": "_all",
				"default_mapping": {"dynamic": True, "enabled": False},
				"default_type": "_default",
				"docvalues_dynamic": False,
				"index_dynamic": True,
				"store_dynamic": True,
				"type_field": "_type",
				"types": {
					type_name: {
						"dynamic": False,
						"enabled": True,
						"properties": {
							VECTOR_FIELD: {
								"enabled": True,
								"dynamic": False,
								"fields": [
									{
										"name": VECTOR_FIELD,
										"type": "vector",
										"dims": settings.dimension,
										"similarity": settings.similarity,
										"vector_index_optimized_for": "recall",
										"index": True,
									}
								],
							},
							TEXT_FIELD: {
								"enabled": True,
								"dynamic": False,
								"fields": [
									{"name": TEXT_FIELD, "type": "text", "store": True, "index": True}
								],
							},
							METADATA_FIELD: {
								"enabled": True,
								"dynamic": True,
								"default_analyzer": "keyword",
							},
						},
					}
				},
			},
			"store": {"indexType": "scorch", "segmentVersion": 16},
		},
		"sourceParams": {},
	}


def _scope(cluster: Any, settings: CouchbaseSettings) -> Any:
	return cluster.bucket(settings.bucket).scope(settings.scope)


def collection_exists(cluster: Any, settings: CouchbaseSettings) -> bool:
	manager = cluster.bucket(settings.bucket).collections()
	for scope in manager.get_all_scopes():
		if scope.name == settings.scope:
			return any(c.name == settings.collection for c in scope.collections)
	return False


def ensure_collection(cluster: Any, settings: CouchbaseSettings) -> bool:
	"""Create the scope/collection when missing. Returns True when something was created."""
	from couchbase.management.collections import CollectionSpec

	manager = cluster.bucket(settings.bucket).collections()
	created = False
	scopes = {s.name: s for s in manager.get_all_scopes()}
	if settings.scope not in scopes:
		manager.create_scope(settings.scope)
		created = True
	existing = {c.name for c in scopes[settings.scope].collections} if settings.scope in scopes else set()
	if settings.collection not in existing:
		manager.create_collection(CollectionSpec(settings.collection, scope_name=settings.scope))
		created = True
	return created


def ensure_primary_index(cluster: Any, settings: CouchbaseSettings) -> None:
	"""A primary query index lets the backend delete, count and list its own chunks.

	The query service learns about a new collection a moment after the data service, so a
	"keyspace not found" answer is retried for a short while before it is raised.
	"""
	statement = f"CREATE PRIMARY INDEX IF NOT EXISTS ON `{settings.bucket}`.`{settings.scope}`.`{settings.collection}`"
	deadline = time.monotonic() + KEYSPACE_WAIT_S
	while True:
		try:
			cluster.query(statement).execute()
		except Exception as exc:
			if type(exc).__name__ != "KeyspaceNotFoundException" or time.monotonic() >= deadline:
				raise
			time.sleep(KEYSPACE_POLL_S)
		else:
			return


def index_exists(cluster: Any, settings: CouchbaseSettings) -> bool:
	indexes = _scope(cluster, settings).search_indexes().get_all_indexes()
	return any(i.name == settings.index_name for i in indexes)


def create_index(cluster: Any, settings: CouchbaseSettings) -> bool:
	"""Create the vector search index. Returns False when it already exists."""
	from couchbase.management.search import SearchIndex

	if index_exists(cluster, settings):
		return False
	definition = index_definition(settings)
	index = SearchIndex(
		name=settings.index_name,
		source_name=settings.bucket,
		idx_type="fulltext-index",
		source_type="gocbcore",
		params=definition["params"],
		plan_params=definition["planParams"],
	)
	_scope(cluster, settings).search_indexes().upsert_index(index)
	wait_until_searchable(cluster, settings)
	return True


def wait_until_searchable(cluster: Any, settings: CouchbaseSettings) -> bool:
	"""Wait until the search service answers for the index. Returns False when the wait ran out.

	Until the partitions are planned, searches fail with "no planPIndexes for indexName". Callers
	that search right after creating the index (a first question, a connection test) would hit that.
	"""
	manager = _scope(cluster, settings).search_indexes()
	deadline = time.monotonic() + INDEX_READY_WAIT_S
	while True:
		try:
			manager.get_indexed_documents_count(settings.index_name)
		except Exception:  # noqa: BLE001 - any answer other than success means not ready yet
			if time.monotonic() >= deadline:
				return False
			time.sleep(KEYSPACE_POLL_S)
		else:
			return True


def delete_index(cluster: Any, settings: CouchbaseSettings) -> bool:
	"""Drop the search index. Returns False when it does not exist."""
	if not index_exists(cluster, settings):
		return False
	_scope(cluster, settings).search_indexes().drop_index(settings.index_name)
	return True


def drop_collection(cluster: Any, settings: CouchbaseSettings) -> None:
	from couchbase.management.collections import CollectionSpec

	manager = cluster.bucket(settings.bucket).collections()
	manager.drop_collection(CollectionSpec(settings.collection, scope_name=settings.scope))
