"""Destroying a source must never touch another site's or source's data on a shared server."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends import redis_backend as rb
from huf.ai.knowledge.backends import scoped_destroy as sd
from huf.ai.knowledge.backends.chroma_backend import ChromaBackend
from huf.ai.knowledge.ingestion import storage_names as sn
from huf.ai.knowledge.sources import teardown as td

SITE, OTHER = "site1.local", "site2.local"


class _SiteCase(unittest.TestCase):
	def setUp(self):
		self._site = getattr(frappe.local, "site", None)
		frappe.local.site = SITE
		self.addCleanup(lambda: setattr(frappe.local, "site", self._site))
		p = patch.object(frappe, "logger", MagicMock())
		p.start()
		self.addCleanup(p.stop)


class _ChromaCollection:
	def __init__(self, name, rows):
		self.name, self.rows = name, rows  # rows: {id: metadata}

	def get(self, include=None, limit=None, offset=0):
		ids = sorted(self.rows)[offset : offset + (limit or len(self.rows))]
		return {"ids": ids, "metadatas": [self.rows[i] for i in ids]}

	def delete(self, ids):
		for i in ids:
			self.rows.pop(i, None)

	def count(self):
		return len(self.rows)


class _ChromaClient:
	def __init__(self):
		self.collections = {}
		self.dropped = []

	def delete_collection(self, name):
		self.dropped.append(name)
		self.collections.pop(name, None)


class TestChromaDestroy(_SiteCase):
	def _setup(self, rows):
		client = _ChromaClient()
		col = _ChromaCollection("huf_docs", rows)
		client.collections["huf_docs"] = col
		backend = ChromaBackend()
		backend.knowledge_source, backend.config = "Docs", {}
		backend.client, backend.collection, backend._initialized = client, col, True
		return backend, client, col

	def test_other_site_same_name_survives(self):
		backend, client, col = self._setup(
			{"a1": {"site_name": SITE, "knowledge_source": "Docs"}, "b1": {"site_name": OTHER, "knowledge_source": "Docs"}}
		)
		backend.destroy()
		self.assertEqual(sorted(col.rows), ["b1"])
		self.assertEqual(client.dropped, [])

	def test_other_source_in_same_collection_survives(self):
		backend, client, col = self._setup(
			{"a1": {"site_name": SITE, "knowledge_source": "Docs"}, "a2": {"site_name": SITE, "knowledge_source": "Other"}}
		)
		backend.destroy()
		self.assertEqual(sorted(col.rows), ["a2"])
		self.assertEqual(client.dropped, [])

	def test_collection_dropped_when_nothing_else_is_left(self):
		backend, client, col = self._setup({"a1": {"site_name": SITE, "knowledge_source": "Docs"}})
		backend.destroy()
		self.assertEqual(client.dropped, ["huf_docs"])

	def test_legacy_siteless_chunks_removed_when_no_other_site_present(self):
		backend, client, col = self._setup({"l1": {"knowledge_source": "Docs"}})
		backend.destroy()
		self.assertEqual(col.rows, {})
		self.assertEqual(client.dropped, ["huf_docs"])

	def test_legacy_siteless_chunks_kept_when_another_site_present(self):
		backend, client, col = self._setup(
			{"l1": {"knowledge_source": "Docs"}, "b1": {"site_name": OTHER, "knowledge_source": "Docs"}}
		)
		backend.destroy()
		self.assertEqual(sorted(col.rows), ["b1", "l1"])

	def test_paginates_past_one_page(self):
		rows = {f"id{i:05d}": {"site_name": SITE, "knowledge_source": "Docs"} for i in range(sd.PAGE + 3)}
		rows["zzz"] = {"site_name": OTHER, "knowledge_source": "Docs"}
		backend, client, col = self._setup(rows)
		backend.destroy()
		self.assertEqual(list(col.rows), ["zzz"])

	def test_new_chunks_carry_the_site(self):
		meta = ChromaBackend()._build_chunk_metadata({"input_id": "i", "input_type": "t"}, "c1")
		self.assertEqual(meta["site_name"], SITE)


class _FakeRedis:
	"""Documents keyed by id with site/source tags; parses the tag query the backend sends."""

	def __init__(self, docs):
		self.docs = dict(docs)  # key -> (site, source)
		self.ft_calls = []

	def ft(self, name):
		return SimpleNamespace(search=self._search, info=lambda: {"num_docs": str(len(self.docs))})

	def _search(self, query):
		import re

		site, source = re.findall(r"\{([^}]*)\}", query.query_string())
		unesc = lambda v: re.sub(r"\\(.)", r"\1", v)
		hits = [k for k, v in self.docs.items() if v == (unesc(site), unesc(source))]
		return SimpleNamespace(docs=[SimpleNamespace(id=k) for k in hits[:500]])

	def delete(self, key):
		self.docs.pop(key, None)


class TestRedisDestroy(_SiteCase):
	def _backend(self, docs):
		client = _FakeRedis(docs)
		backend = rb.RedisBackend()
		backend.knowledge_source, backend.index_name = "Docs", "huf_docs"
		backend.redis_client, backend.index, backend._initialized = client, MagicMock(), True
		backend.index.name = "huf_docs"
		return backend, client

	def test_other_site_same_name_keeps_docs_and_index(self):
		backend, client = self._backend({"k1": (SITE, "Docs"), "k2": (OTHER, "Docs"), "k3": (SITE, "Other")})
		backend.destroy()
		self.assertEqual(sorted(client.docs), ["k2", "k3"])
		backend.index.delete.assert_not_called()

	def test_index_dropped_when_empty(self):
		backend, client = self._backend({"k1": (SITE, "Docs")})
		backend.destroy()
		self.assertEqual(client.docs, {})
		backend.index.delete.assert_called_once_with(drop=False)

	def test_clear_never_drops_the_shared_index(self):
		backend, client = self._backend({"k1": (SITE, "Docs"), "k2": (OTHER, "Docs")})
		backend.clear()
		self.assertEqual(sorted(client.docs), ["k2"])
		backend.index.delete.assert_not_called()

	def test_count_failure_keeps_index(self):
		backend, client = self._backend({"k1": (SITE, "Docs")})
		client.ft = lambda name: SimpleNamespace(search=client._search, info=MagicMock(side_effect=RuntimeError("x")))
		backend.destroy()
		backend.index.delete.assert_not_called()


class TestWeaviateDropIfEmpty(unittest.TestCase):
	def _client(self, total=None, error=None):
		agg = MagicMock()
		if error:
			agg.over_all.side_effect = error
		else:
			agg.over_all.return_value = SimpleNamespace(total_count=total)
		client = MagicMock()
		client.collections.get.return_value = SimpleNamespace(aggregate=agg)
		return client

	def test_class_kept_while_objects_remain(self):
		client = self._client(total=3)
		self.assertFalse(sd.weaviate_drop_class_if_empty(client, "Shared"))
		client.collections.delete.assert_not_called()

	def test_empty_class_is_deleted(self):
		client = self._client(total=0)
		self.assertTrue(sd.weaviate_drop_class_if_empty(client, "Shared"))
		client.collections.delete.assert_called_once_with("Shared")

	def test_aggregate_failure_keeps_class(self):
		client = self._client(error=RuntimeError("x"))
		with patch.object(frappe, "logger", MagicMock()):
			self.assertFalse(sd.weaviate_drop_class_if_empty(client, "Shared"))
		client.collections.delete.assert_not_called()


class TestStorageNameCollisions(_SiteCase):
	def _names(self, names):
		return patch.object(frappe, "get_all", return_value=names)

	def test_collision_detected_for_new_source(self):
		doc = SimpleNamespace(name="Docs-A", is_new=lambda: True)
		with self._names(["Docs A"]), patch.object(frappe, "throw", side_effect=frappe.ValidationError) as throw:
			with self.assertRaises(frappe.ValidationError):
				sn.check_storage_name(doc)
		self.assertIn("Docs A", throw.call_args.args[0])

	def test_distinct_names_pass(self):
		doc = SimpleNamespace(name="Docs B", is_new=lambda: True)
		with self._names(["Docs A"]):
			sn.check_storage_name(doc)

	def test_existing_source_not_blocked(self):
		doc = SimpleNamespace(name="Docs-A", is_new=lambda: False)
		with self._names(["Docs A"]):
			sn.check_storage_name(doc)

	def test_teardown_keeps_files_claimed_by_other_source(self):
		snap = {"name": "Docs-A", "knowledge_type": "faiss", "config": {}}
		backend_cls = MagicMock()
		with self._names(["Docs A"]), patch("huf.ai.knowledge.backends.get_backend", return_value=backend_cls), \
			patch.object(td, "remove_path") as rp, patch.object(td, "remove_sqlite_files") as rs:
			self.assertEqual(td.run_teardown(snap), [])
		backend_cls.return_value.destroy.assert_not_called()
		rp.assert_not_called()
		rs.assert_not_called()

	def test_teardown_removes_files_when_unclaimed(self):
		snap = {"name": "Docs-A", "knowledge_type": "faiss", "config": {}}
		backend_cls = MagicMock()
		with self._names([]), patch("huf.ai.knowledge.backends.get_backend", return_value=backend_cls), \
			patch.object(td, "remove_path") as rp, patch.object(td, "remove_sqlite_files"), \
			patch.object(td, "get_files_path", return_value="/tmp/x"):
			td.run_teardown(snap)
		backend_cls.return_value.destroy.assert_called_once()
		self.assertTrue(rp.called)

	def test_external_backend_still_destroyed_on_name_clash(self):
		snap = {"name": "Docs-A", "knowledge_type": "redis", "config": {}}
		backend_cls = MagicMock()
		with self._names(["Docs A"]), patch("huf.ai.knowledge.backends.get_backend", return_value=backend_cls), \
			patch.object(td, "remove_path"), patch.object(td, "remove_sqlite_files"):
			td.run_teardown(snap)
		backend_cls.return_value.destroy.assert_called_once()


class TestRenameWarning(_SiteCase):
	def _rename(self, knowledge_type):
		from huf.huf.doctype.knowledge_source.knowledge_source import KnowledgeSource

		doc = SimpleNamespace(knowledge_type=knowledge_type)
		with patch("huf.ai.knowledge.sources.teardown.rename_local_storage"):
			KnowledgeSource.after_rename(doc, "Old", "New")
		return frappe.logger.return_value.warning

	def test_external_backend_logs_that_index_keeps_old_name(self):
		self.assertIn("keeps the old name", self._rename("redis").call_args.args[0])

	def test_local_backend_is_silent(self):
		self._rename("faiss").assert_not_called()


class TestRedisDeleteNoProgress(unittest.TestCase):
	def test_stale_index_entries_do_not_loop_forever(self):
		from unittest import mock

		from huf.ai.knowledge.backends.scoped_destroy import redis_delete_scoped

		doc = mock.Mock(id="k1")
		client = mock.Mock()
		client.ft.return_value.search.return_value.docs = [doc]
		client.delete.return_value = 0
		with mock.patch.dict("sys.modules", {"redis.commands.search.query": mock.Mock()}):
			self.assertEqual(redis_delete_scoped(client, "idx", "s", "src", lambda v: v), 0)
		self.assertEqual(client.delete.call_count, 1)
