"""Every backend that Test connection can reach either probes read-only or cleans up what it created."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.knowledge.api import connection
from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, get_backend
from huf.ai.knowledge.backends.elasticsearch_backend import SearchEngineBackend
from huf.ai.knowledge.backends.qdrant_backend import QdrantBackend
from huf.ai.knowledge.library.readonly_probes import PROBES

DISCARD_HOOKS = ("discard_created_collection", "discard_created_index")
READONLY_BRANCHES = {"weaviate", "chroma", "pinecone"}  # inline branches of connection._readonly_probe
LOCAL_ONLY = {"sqlite_fts", "sqlite_vec", "sqlite_hybrid", "faiss", "zvec", "external_http", "external_mcp"}


def _hooks(cls):
	return [n for n in DISCARD_HOOKS if callable(getattr(cls, n, None))]


class TestEveryBackendIsCovered(unittest.TestCase):
	def test_each_builtin_type_is_readonly_local_or_cleans_up(self):
		for ktype in _BUILTIN_BACKENDS:
			with self.subTest(ktype=ktype):
				readonly = ktype in PROBES or ktype in READONLY_BRANCHES
				cleans = bool(_hooks(get_backend(ktype)))
				self.assertTrue(
					readonly or cleans or ktype in LOCAL_ONLY,
					f"{ktype}: Test connection would create server objects and never remove them",
				)

	def test_search_engines_share_one_discard_hook(self):
		for ktype in ("elasticsearch", "opensearch"):
			with self.subTest(ktype=ktype):
				cls = get_backend(ktype)
				self.assertTrue(issubclass(cls, SearchEngineBackend))
				self.assertEqual(_hooks(cls), ["discard_created_index"])

	def test_qdrant_has_collection_hook(self):
		self.assertEqual(_hooks(QdrantBackend), ["discard_created_collection"])

	def test_readonly_types_never_instantiate_a_backend(self):
		for ktype in sorted(PROBES):
			with self.subTest(ktype=ktype), patch.dict(PROBES, {ktype: MagicMock(return_value=(True, "Healthy"))}):
				self.assertEqual(connection._readonly_probe(ktype, {}), (True, "Healthy"))
				with patch.object(connection, "get_backend") as gb:
					connection._readonly_probe(ktype, {})
				gb.assert_not_called()


class TestHelperContract(unittest.TestCase):
	def test_helper_runs_every_hook_present_and_swallows_all_errors(self):
		class Both:
			calls = []  # noqa: RUF012

			def discard_created_collection(self):
				Both.calls.append("c")
				raise ValueError("x")

			def discard_created_index(self):
				Both.calls.append("i")
				raise KeyError("y")

		connection._discard_probe_artifacts(Both())
		self.assertEqual(Both.calls, ["c", "i"])

	def test_helper_with_no_hooks_is_a_noop(self):
		connection._discard_probe_artifacts(SimpleNamespace())

	def test_helper_ignores_instance_only_attributes(self):
		inst = SimpleNamespace(discard_created_index=MagicMock())
		connection._discard_probe_artifacts(inst)
		inst.discard_created_index.assert_not_called()


class TestRepeatedProbeLeavesNothing(unittest.TestCase):
	"""Two probes in a row against a recording fake server: no probe collection or index remains."""

	def setUp(self):
		from huf.ai.knowledge.backends import qdrant_backend as qb

		p = patch.object(qb, "qmodels", MagicMock(), create=True)  # client package may be absent
		p.start()
		self.addCleanup(p.stop)

	def _qdrant(self, server):
		client = MagicMock()
		client.collection_exists.side_effect = lambda n: n in server
		client.create_collection.side_effect = lambda collection_name, **_k: server.add(collection_name)
		client.delete_collection.side_effect = lambda n: server.discard(n)
		b = QdrantBackend.__new__(QdrantBackend)
		b.client, b.collection_name, b.dimension = client, "huf_site_connectiontest", 8
		return b

	def test_qdrant_twice_and_preexisting_untouched(self):
		server = set()
		for _ in range(2):
			b = self._qdrant(server)
			b._existing_dimension = lambda: 8
			b._ensure_collection()
			self.assertIn("huf_site_connectiontest", server)
			b.discard_created_collection()
			self.assertEqual(server, set())
		server.add("huf_site_connectiontest")  # created by someone else
		b = self._qdrant(server)
		b._existing_dimension = lambda: 8
		b._ensure_collection()
		b.discard_created_collection()
		self.assertEqual(server, {"huf_site_connectiontest"})


if __name__ == "__main__":
	unittest.main()
