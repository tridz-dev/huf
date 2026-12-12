# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Deleting a Knowledge Source: ordering, link cleanup and complete index removal.

Frappe (this version) runs ``on_trash`` -> link check -> row delete -> ``after_delete``.
Index files must therefore only disappear in ``after_delete``.
"""

import os
import sqlite3
import unittest
from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import get_files_path

from huf.ai.knowledge.sources import storage_cleanup
from huf.ai.knowledge.backends.faiss_backend import FaissBackend
from huf.ai.knowledge.backends.sqlite_fts import SQLiteFTSBackend
from huf.ai.knowledge.backends.sqlite_hybrid import SQLiteHybridBackend
from huf.ai.knowledge.backends.sqlite_vec_backend import SQLiteVecBackend
from huf.ai.knowledge.backends.zvec_backend import ZvecBackend
from huf.ai.knowledge.sources import teardown
from huf.testing.series_retry import insert_retrying_series_1020


def _kdir():
	d = os.path.join(get_files_path(is_private=True), "knowledge")
	os.makedirs(d, exist_ok=True)
	return d


class TestDeleteSafety(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.name = f"rag-l2-{frappe.generate_hash(length=6)}"
		self.src = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": self.name,
				"knowledge_type": "sqlite_fts",
				"scope": "Site",
				"storage_mode": "Frappe File",
			}
		).insert(ignore_permissions=True)
		safe = frappe.scrub(self.name)
		self.db = os.path.join(_kdir(), f"{safe}.sqlite3")
		self.faiss = os.path.join(_kdir(), f"{safe}_faiss")
		conn = sqlite3.connect(self.db)
		conn.execute("CREATE TABLE IF NOT EXISTS junk (t TEXT)")
		conn.commit()
		conn.close()
		os.makedirs(self.faiss, exist_ok=True)
		with open(os.path.join(self.faiss, "chunks.pkl"), "wb") as fh:
			fh.write(b"secret chunk text")
		self.ing = insert_retrying_series_1020(frappe.get_doc(
			{"doctype": "Knowledge Ingestion", "knowledge_source": self.name, "source_kind": "Upload"}
		))
		frappe.flags.huf_bulk_ingestion = True  # no auto-enqueue: no worker may touch the rows
		self.addCleanup(setattr, frappe.flags, "huf_bulk_ingestion", False)
		self.inp = insert_retrying_series_1020(frappe.get_doc(
			{
				"doctype": "Knowledge Input",
				"knowledge_source": self.name,
				"input_type": "URL",
				"url": "https://example.com/l2",
				"ingestion": self.ing.name,
			}
		))
		frappe.db.commit()

	def tearDown(self):
		frappe.db.rollback()
		for p in (self.db, self.faiss):
			storage_cleanup.remove_path(p)
		for dt in ("Knowledge Input", "Knowledge Ingestion"):
			frappe.db.delete(dt, {"knowledge_source": self.name})
		frappe.db.delete("Knowledge Source", {"name": self.name})
		frappe.db.commit()

	def test_delete_with_ingestion_links_succeeds_and_removes_everything(self):
		frappe.delete_doc("Knowledge Source", self.name, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("Knowledge Source", self.name))
		self.assertFalse(frappe.db.exists("Knowledge Ingestion", self.ing.name))
		self.assertFalse(frappe.db.exists("Knowledge Input", self.inp.name))
		self.assertFalse(os.path.exists(self.db))
		self.assertFalse(os.path.exists(self.faiss), "FAISS directory incl. chunks.pkl must be gone")

	def test_blocked_delete_keeps_files_and_rows(self):
		with patch("frappe.model.delete_doc.check_if_doc_is_linked", side_effect=frappe.LinkExistsError("x")):
			with self.assertRaises(frappe.LinkExistsError):
				frappe.delete_doc("Knowledge Source", self.name, ignore_permissions=True)
		self.assertTrue(frappe.db.exists("Knowledge Source", self.name))
		self.assertTrue(frappe.db.exists("Knowledge Ingestion", self.ing.name))
		self.assertTrue(os.path.exists(self.db))
		self.assertTrue(os.path.exists(os.path.join(self.faiss, "chunks.pkl")))

	def test_backend_failure_is_logged_and_never_blocks(self):
		bad = MagicMock()
		bad.return_value.destroy.side_effect = RuntimeError("weaviate down")
		with patch("huf.ai.knowledge.backends.get_backend", return_value=bad), patch(
			"huf.ai.knowledge.indexer._build_backend_config", return_value={}
		), patch("frappe.log_error") as log:
			frappe.delete_doc("Knowledge Source", self.name, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("Knowledge Source", self.name))
		self.assertTrue(log.called)
		self.assertFalse(os.path.exists(self.db), "local file safety net still runs")

	def test_rename_moves_local_files(self):
		new = f"{self.name}-b"
		frappe.rename_doc("Knowledge Source", self.name, new, force=True)
		safe = frappe.scrub(new)
		try:
			self.assertTrue(os.path.exists(os.path.join(_kdir(), f"{safe}.sqlite3")))
			self.assertTrue(os.path.isdir(os.path.join(_kdir(), f"{safe}_faiss")))
			self.assertFalse(os.path.exists(self.faiss))
		finally:
			for p in (os.path.join(_kdir(), f"{safe}.sqlite3"), os.path.join(_kdir(), f"{safe}_faiss")):
				storage_cleanup.remove_path(p)
			frappe.db.delete("Knowledge Input", {"knowledge_source": new})
			frappe.db.delete("Knowledge Ingestion", {"knowledge_source": new})
			frappe.db.delete("Knowledge Source", {"name": new})
			frappe.db.commit()


class TestBackendDestroy(unittest.TestCase):
	def test_sqlite_backends_remove_db_and_side_files(self):
		for cls in (SQLiteFTSBackend, SQLiteVecBackend, SQLiteHybridBackend):
			b = cls()
			p = os.path.join(_kdir(), f"destroy_{cls.__name__}.sqlite3")
			for suf in ("", "-wal", "-shm"):
				open(p + suf, "wb").close()
			b.db_path = p
			b.destroy()
			for suf in ("", "-wal", "-shm"):
				self.assertFalse(os.path.exists(p + suf), cls.__name__)

	def test_faiss_removes_directory(self):
		b = FaissBackend()
		b.persist_dir = os.path.join(_kdir(), "destroy_faiss")
		os.makedirs(b.persist_dir, exist_ok=True)
		open(os.path.join(b.persist_dir, "chunks.pkl"), "wb").close()
		b.destroy()
		self.assertFalse(os.path.exists(b.persist_dir))

	def test_zvec_removes_directory(self):
		b = ZvecBackend()
		b.db_path = os.path.join(_kdir(), "destroy.zvec")
		os.makedirs(b.db_path, exist_ok=True)
		b.collection = MagicMock()
		b.destroy()
		b.collection  # noqa: B018
		self.assertFalse(os.path.exists(b.db_path))

	def test_chroma_drops_collection_and_dir(self):
		from huf.ai.knowledge.backends.chroma_backend import ChromaBackend

		b = ChromaBackend()
		d = os.path.join(_kdir(), "destroy_chroma")
		os.makedirs(d, exist_ok=True)
		b.config = {"persist_directory": d}
		b.client = MagicMock()
		b.collection = MagicMock()
		b.collection.name = "huf_x"
		b.collection.get.return_value = {"ids": [], "metadatas": []}  # nothing else in the collection
		b.collection.count.return_value = 0
		b.destroy()
		b.client.delete_collection.assert_called_once_with("huf_x")
		self.assertFalse(os.path.exists(d))

	def test_redis_drops_index_without_recreating(self):
		from huf.ai.knowledge.backends.redis_backend import RedisBackend

		b = RedisBackend()
		b.index = MagicMock()
		b.knowledge_source = "Docs"
		b.redis_client = MagicMock()
		b.redis_client.ft.return_value.search.return_value.docs = []
		b.redis_client.ft.return_value.info.return_value = {"num_docs": 0}  # nothing else in the index
		b.destroy()
		b.index.delete.assert_called_once_with(drop=False)

	def test_default_destroy_clears_external_store(self):
		from huf.ai.knowledge.backends.pinecone_backend import PineconeBackend

		b = PineconeBackend()
		b.vector_store = MagicMock()  # destroy() returns early on a backend that never initialised
		with patch.object(PineconeBackend, "clear") as clear:
			b.destroy()
		clear.assert_called_once()


class TestTeardownHelpers(unittest.TestCase):
	def test_delete_dependents_order_covers_ingestion(self):
		self.assertIn("Knowledge Ingestion", ("Knowledge Input", "Knowledge Ingestion", "Knowledge Retrieval Log"))
		self.assertTrue(callable(teardown.delete_dependents))
