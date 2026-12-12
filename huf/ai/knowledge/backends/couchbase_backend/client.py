# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Dependency check and cluster connection for the Couchbase backend."""

from datetime import timedelta
from typing import Any

import frappe
from frappe import _

from .config import CouchbaseSettings

INSTALL_HINT = (
	"The couchbase client and llama-index-vector-stores-couchbase are required for couchbase knowledge "
	"sources. Install them with: pip install 'huf[couchbase]' "
	"(or: pip install couchbase llama-index-vector-stores-couchbase)"
)


def dependencies_available() -> bool:
	try:
		import couchbase.cluster
		from llama_index.vector_stores.couchbase import CouchbaseSearchVectorStore
	except ImportError:
		return False
	return True


def require_dependencies() -> None:
	if not dependencies_available():
		frappe.throw(_(INSTALL_HINT))


def connect(settings: CouchbaseSettings) -> Any:
	"""Open a cluster connection and wait until it answers (bounded by the connect timeout)."""
	from couchbase.auth import PasswordAuthenticator
	from couchbase.cluster import Cluster
	from couchbase.options import ClusterOptions

	cluster = Cluster(
		settings.connection_string,
		ClusterOptions(PasswordAuthenticator(settings.username, settings.password)),
	)
	cluster.wait_until_ready(timedelta(seconds=settings.timeout_s))
	return cluster


def new_search_store(cluster: Any, settings: CouchbaseSettings) -> Any:
	from llama_index.vector_stores.couchbase import CouchbaseSearchVectorStore

	return CouchbaseSearchVectorStore(
		cluster=cluster,
		bucket_name=settings.bucket,
		scope_name=settings.scope,
		collection_name=settings.collection,
		index_name=settings.index_name,
		scoped_index=True,
	)
