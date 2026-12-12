# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Couchbase vector backend using the LlamaIndex Couchbase search vector store.

The client libraries are an optional extra (``pip install 'huf[couchbase]'``); initialising the
backend without them raises an error carrying the install hint. HUF resolves and generates
embeddings, LlamaIndex owns the vector-store adapter.

Tenant isolation:

* Every source gets its own collection ``huf_<site>_<source>`` unless a collection override
  points several sources or sites at a shared one.
* Every chunk carries ``site_name`` and ``knowledge_source`` metadata. Searches send them as
  mandatory filters and every returned hit is checked again client-side; deletes, counts and
  listings are pinned to them, so a shared collection never leaks across tenants.
* Metadata filters use the shared typed contract (``huf.ai.knowledge.filters``): the
  operators in ``filters.CAPABILITIES`` are honoured and anything else raises
  ``UnsupportedFilterError``. Returned hits are re-evaluated against the filter, so a
  server that ignores part of a query can never return rows that break it.
"""

from .backend import CouchbaseBackend

__all__ = ["CouchbaseBackend"]
