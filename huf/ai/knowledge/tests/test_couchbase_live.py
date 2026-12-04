"""Live integration test for the Couchbase backend, skipped unless a cluster is configured.

    HUF_TEST_COUCHBASE_URL=couchbase://127.0.0.1 HUF_TEST_COUCHBASE_USER=... \\
    HUF_TEST_COUCHBASE_PASSWORD=... HUF_TEST_COUCHBASE_BUCKET=... \\
    bench --site <site> run-tests --module huf.ai.knowledge.tests.test_couchbase_live

Needs Couchbase Server 7.6+ with the search service, the optional ``huf[couchbase]`` extra, and a
user that may create collections and search indexes in the bucket.
"""

import os
import time
import unittest
import uuid
from unittest.mock import patch

from urllib.parse import urlparse

from huf.ai.knowledge.backends.couchbase_backend import CouchbaseBackend, client, config as cb_config
from huf.ai.knowledge.testing.conformance import fake_embedding

URL = os.environ.get("HUF_TEST_COUCHBASE_URL")
SKIP = (
	None
	if URL and client.dependencies_available()
	else "HUF_TEST_COUCHBASE_URL not set or the couchbase extra is not installed"
)
DIM = 16


@unittest.skipIf(SKIP, SKIP or "")
class TestCouchbaseLive(unittest.TestCase):
	def _config(self, **extra):
		return {
			"couchbase_connection_string": URL,
			"couchbase_username": os.environ["HUF_TEST_COUCHBASE_USER"],
			"couchbase_password": os.environ["HUF_TEST_COUCHBASE_PASSWORD"],
			"couchbase_bucket": os.environ["HUF_TEST_COUCHBASE_BUCKET"],
			"vector_dimension": DIM,
			**extra,
		}

	def setUp(self):
		# A plaintext couchbase:// URL is refused for non-loopback hosts. A throwaway test cluster in a
		# container is reachable on a private address, so allow exactly the hosts named by the test URL.
		hosts = {h.rsplit(":", 1)[0].strip("[]") for h in urlparse(URL).netloc.split(",")}
		local = patch.object(cb_config, "LOCAL_HOSTS", set(cb_config.LOCAL_HOSTS) | hosts)
		local.start()
		self.addCleanup(local.stop)
		for p in (
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "fake"}),
			patch(
				"huf.ai.knowledge.embedding.get_embeddings",
				side_effect=lambda texts, **k: [fake_embedding(t, DIM) for t in texts],
			),
			patch(
				"huf.ai.knowledge.embedding.get_embedding", side_effect=lambda text, **k: fake_embedding(text, DIM)
			),
		):
			p.start()
			self.addCleanup(p.stop)
		self.source = f"live{uuid.uuid4().hex[:8]}"
		self.backend = CouchbaseBackend()
		self.backend.initialize(self.source, self._config())
		self.addCleanup(self.backend.destroy)

	def test_round_trip_filter_delete(self):
		chunks = [
			{"chunk_id": f"c{i}", "input_id": "in1", "input_type": "Text", "text": f"alpha {i}",
			 "source_title": "T", "chunk_index": i, "metadata": {"year": 2020 + i}}
			for i in range(3)
		]
		self.assertEqual(self.backend.add_chunks(chunks), 3)
		self.assertTrue(self.backend.test_connection()[0])
		self.assertEqual(self.backend.get_stats()["chunk_count"], 3)
		hits = self._search_until_visible(
			self.backend, "alpha", spec={"field": "year", "op": "gte", "value": 2021}
		)
		self.assertTrue(hits)
		self.assertTrue(all(h.metadata["year"] >= 2021 for h in hits))
		self.assertEqual(self.backend.delete_chunks("in1"), 3)
		self.assertEqual(self.backend.get_stats()["chunk_count"], 0)

	@staticmethod
	def _search_until_visible(backend, query, spec=None, timeout=30):
		"""Search indexing is asynchronous: wait for a fresh write to show up before asserting on it."""
		deadline = time.monotonic() + timeout
		while True:
			hits = backend.search_with_filter(query, top_k=10, spec=spec)
			if hits or time.monotonic() >= deadline:
				return hits
			time.sleep(1)

	def test_sources_sharing_a_collection_stay_isolated(self):
		shared = f"shared{uuid.uuid4().hex[:8]}"
		first = CouchbaseBackend()
		first.initialize(self.source, self._config(couchbase_collection=shared))
		self.addCleanup(first.destroy)
		other_source = f"live{uuid.uuid4().hex[:8]}"
		second = CouchbaseBackend()
		second.initialize(other_source, self._config(couchbase_collection=shared))
		self.addCleanup(second.destroy)
		row = {"input_id": "in1", "input_type": "Text", "source_title": "T", "chunk_index": 0, "metadata": {}}
		first.add_chunks([{**row, "chunk_id": "a1", "text": "alpha first"}])
		second.add_chunks([{**row, "chunk_id": "b1", "text": "alpha second"}])
		for backend, expected in ((first, "alpha first"), (second, "alpha second")):
			hits = self._search_until_visible(backend, "alpha", timeout=90)
			st = backend.settings
			indexed = backend.cluster.bucket(st.bucket).scope(st.scope).search_indexes().get_indexed_documents_count(st.index_name)
			self.assertEqual([h.text for h in hits], [expected], f"index {st.index_name} indexed={indexed}")
		self.assertEqual(first.delete_chunks("in1"), 1)
		self.assertEqual(second.get_stats()["chunk_count"], 1)
