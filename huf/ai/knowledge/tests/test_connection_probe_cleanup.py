"""Test connection removes the collection/index its own probe created (Qdrant, Elasticsearch), and nothing else."""

import unittest
from unittest.mock import MagicMock

from huf.ai.knowledge.api import connection
from huf.ai.knowledge.backends import qdrant_backend as qb
from huf.ai.knowledge.backends.elasticsearch_backend import ElasticsearchBackend


def _qdrant(client):
	b = qb.QdrantBackend.__new__(qb.QdrantBackend)
	b.client, b.collection_name, b.dimension = client, "huf_site_connectiontest", 8
	return b


def _es(client):
	b = ElasticsearchBackend.__new__(ElasticsearchBackend)
	b.client, b.index_name, b._label = client, "huf_site_connectiontest", "Elasticsearch"
	return b


class TestDiscard(unittest.TestCase):
	def test_qdrant_deletes_only_when_created(self):
		client = MagicMock()
		b = _qdrant(client)
		b.discard_created_collection()
		client.delete_collection.assert_not_called()  # pre-existing collection is never touched
		b._created_collection = True
		b.discard_created_collection()
		client.delete_collection.assert_called_once_with("huf_site_connectiontest")

	def test_qdrant_ensure_collection_flags_creation(self):
		client = MagicMock()
		client.collection_exists.return_value = False
		b = _qdrant(client)
		b._ensure_collection()
		self.assertTrue(b._created_collection)
		client2 = MagicMock()
		client2.collection_exists.return_value = True
		b2 = _qdrant(client2)
		b2._existing_dimension = lambda: 8
		b2._ensure_collection()
		self.assertFalse(getattr(b2, "_created_collection", False))

	def test_qdrant_cleanup_error_is_swallowed(self):
		client = MagicMock()
		client.delete_collection.side_effect = RuntimeError("boom")
		b = _qdrant(client)
		b._created_collection = True
		b.discard_created_collection()  # must not raise

	def test_es_deletes_only_when_created(self):
		client = MagicMock()
		b = _es(client)
		b.discard_created_index()
		client.indices.delete.assert_not_called()
		b._created_index = True
		b.discard_created_index()
		client.indices.delete.assert_called_once_with(index="huf_site_connectiontest")

	def test_es_ensure_index_flags_creation(self):
		client = MagicMock()
		client.indices.exists.return_value = False
		b = _es(client)
		b._create_index = MagicMock(return_value=True)
		b._ensure_index()
		self.assertTrue(b._created_index)

	def test_es_lost_creation_race_never_deletes_the_other_index(self):
		try:
			import elasticsearch
		except ImportError:
			self.skipTest("elasticsearch (search-engines extra) is not installed")

		client = MagicMock()
		client.indices.exists.return_value = False
		err = elasticsearch.BadRequestError("resource_already_exists_exception", MagicMock(), {})
		client.indices.create.side_effect = err
		b = _es(client)
		b._index_body = lambda: {"mappings": {}}
		b._ensure_index()
		self.assertFalse(b._created_index)
		b.discard_created_index()
		client.indices.delete.assert_not_called()

	def test_es_cleanup_error_is_swallowed(self):
		client = MagicMock()
		client.indices.delete.side_effect = RuntimeError("boom")
		b = _es(client)
		b._created_index = True
		b.discard_created_index()


class TestHelper(unittest.TestCase):
	def test_helper_calls_available_hooks_and_never_raises(self):
		backend = MagicMock()
		backend.discard_created_collection.side_effect = RuntimeError("x")
		connection._discard_probe_artifacts(backend)  # MagicMock instance attrs are not on the type: no-op
		connection._discard_probe_artifacts(object())

	def _run_probe(self, ktype, backend):
		from unittest.mock import patch

		with (
			patch.object(connection.frappe, "has_permission", return_value=True),
			patch.object(connection.frappe, "get_roles", return_value=["Guest"]),
			patch.object(connection, "host_allowed", return_value=True),
			patch.object(connection, "_build_backend_config", return_value={}),
			patch.object(connection, "get_backend", return_value=lambda: backend),
		):
			return connection.test_connection({"knowledge_type": ktype})

	def test_probe_cleans_up_and_keeps_result_even_if_cleanup_fails(self):
		backend = MagicMock()
		backend.health_check.return_value = (True, "Connected")
		type(backend).discard_created_index = MagicMock(side_effect=RuntimeError("cleanup failed"))
		out = self._run_probe("elasticsearch", backend)
		self.assertTrue(out["ok"], out)
		type(backend).discard_created_index.assert_called_once()

	def test_probe_cleans_up_when_health_check_fails(self):
		backend = MagicMock()
		backend.health_check.return_value = (False, "connection refused")
		type(backend).discard_created_collection = MagicMock()
		out = self._run_probe("qdrant", backend)
		self.assertFalse(out["ok"])
		type(backend).discard_created_collection.assert_called_once()
