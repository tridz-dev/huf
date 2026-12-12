# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Site- and source-scoped data operations (SQL++) for the Couchbase backend.

Every statement is pinned to ``site_name`` + ``knowledge_source`` with named parameters, so a
collection shared by several sources or sites is never read or deleted across tenants.
"""

from typing import Any

from .config import CouchbaseSettings

MAX_LISTED = 10000


def _keyspace(settings: CouchbaseSettings) -> str:
	return f"`{settings.bucket}`.`{settings.scope}`.`{settings.collection}`"


def _where(input_id: str | None) -> str:
	clause = "metadata.site_name = $site AND metadata.knowledge_source = $source"
	return clause + (" AND metadata.input_id = $input_id" if input_id is not None else "")


def _options(site: str, source: str, input_id: str | None) -> Any:
	from couchbase.n1ql import QueryScanConsistency
	from couchbase.options import QueryOptions

	params = {"site": site, "source": source}
	if input_id is not None:
		params["input_id"] = input_id
	return QueryOptions(named_parameters=params, scan_consistency=QueryScanConsistency.REQUEST_PLUS)


def count(cluster: Any, settings: CouchbaseSettings, site: str, source: str, input_id: str | None = None) -> int:
	sql = f"SELECT COUNT(*) AS n FROM {_keyspace(settings)} WHERE {_where(input_id)}"  # noqa: S608
	rows = list(cluster.query(sql, _options(site, source, input_id)).rows())
	return int(rows[0]["n"]) if rows else 0


def delete(cluster: Any, settings: CouchbaseSettings, site: str, source: str, input_id: str | None = None) -> int:
	"""Delete this source's chunks (of one input when given). Returns how many were removed."""
	sql = f"DELETE FROM {_keyspace(settings)} WHERE {_where(input_id)} RETURNING META().id AS id"  # noqa: S608 - identifiers are validated, values are bound
	return len(list(cluster.query(sql, _options(site, source, input_id)).rows()))


def list_rows(cluster: Any, settings: CouchbaseSettings, site: str, source: str, input_id: str) -> list[dict[str, Any]]:
	"""Text and metadata of one input's chunks (capped at ``MAX_LISTED``)."""
	sql = f"SELECT META().id AS id, text, metadata FROM {_keyspace(settings)} WHERE {_where(input_id)} LIMIT {MAX_LISTED}"  # noqa: S608 - identifiers validated, values bound
	return list(cluster.query(sql, _options(site, source, input_id)).rows())
