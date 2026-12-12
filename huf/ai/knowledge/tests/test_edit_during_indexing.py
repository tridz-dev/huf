"""Real sequence: worker running -> user edits -> worker finishes (frappe faked)."""

import types
import unittest
from unittest.mock import MagicMock, patch

import frappe as real_frappe

from huf.ai.knowledge import indexer
from huf.ai.knowledge.lifecycle import reindex_on_edit as r


class FakeCache:
	def __init__(self):
		self.d = {}

	def set(self, k, v, ex=None, nx=False):
		if nx and k in self.d:
			return False
		self.d[k] = v
		return True

	def delete(self, k):
		self.d.pop(k, None)

	set_value = lambda self, k, v, expires_in_sec=None: self.d.__setitem__(k, v)  # noqa: E731
	get_value = lambda self, k: self.d.get(k)  # noqa: E731
	delete_value = delete


class World:
	"""One Knowledge Input row, its RQ job status, and the editor's view of it."""

	def __init__(self):
		self.row = {"status": "Pending", "text": "old", "modified": 1}
		self.job = None  # RQ status of process_input_KI-1
		self.cache = FakeCache()
		self.fake = MagicMock()
		self.fake.TimestampMismatchError = real_frappe.TimestampMismatchError
		self.fake.flags = types.SimpleNamespace(huf_bulk_ingestion=False)
		self.fake.cache.return_value = self.cache
		self.fake.db.set_value.side_effect = self._set_value
		self.fake.db.rollback.side_effect = lambda *a, **k: None
		self.fake.get_doc.side_effect = self._get_doc
		self.source = MagicMock(status="Ready", chunk_size=512, chunk_overlap=50, knowledge_type="x")
		self.source.name = "SRC"
		self.backend = MagicMock()
		self.backend.add_chunks.return_value = 2

	def _set_value(self, dt, name, values, *a, **k):
		if dt == "Knowledge Input":
			self.row.update(values)

	def _get_doc(self, dt, name):
		if dt == "Knowledge Source":
			return self.source
		doc = MagicMock()
		doc.name, doc.knowledge_source = "KI-1", "SRC"
		doc.loaded_modified = self.row["modified"]
		doc.update.side_effect = lambda v: None

		def save(**kw):  # Frappe's optimistic lock
			if doc.loaded_modified != self.row["modified"]:
				raise real_frappe.TimestampMismatchError("modified")
			self.row["status"] = doc.status
			self.row["modified"] += 1
			doc.loaded_modified = self.row["modified"]

		doc.save.side_effect = save
		return doc

	def user_edits(self):
		"""What KnowledgeInput.save does on the web worker: validate + on_update."""
		self.row.update(text="new", status="Pending")
		self.row["modified"] += 1
		ed = MagicMock()
		ed.name = "KI-1"
		ed.flags = types.SimpleNamespace(huf_reindex=True, get=lambda k, d=None: ed.flags.__dict__.get(k, d))
		with patch.object(r, "get_job_status", lambda jid: self.job if jid == "process_input_KI-1" else None):
			r.queue_if_edited(ed)
		return ed

	def run(self):
		self.job = r.JobStatus.STARTED
		extracted = types.SimpleNamespace(text=self.row["text"], character_count=3, title="t", metadata={})
		pdoc = types.SimpleNamespace(character_count=3, trace=[])
		with patch.object(indexer, "frappe", self.fake), patch.object(r, "frappe", self.fake), patch("huf.ai.runtime.queues.frappe", self.fake), patch.object(
			indexer, "_extract_text", lambda d: extracted
		), patch.object(indexer, "get_backend", lambda kt: lambda: self.backend), patch.object(
			indexer, "_build_backend_config", lambda s: {}
		), patch.object(
			indexer, "_scan_before_extract", lambda d: None
		), patch.object(
			indexer, "_run_ingestion_pipeline", lambda d, s: (pdoc, "hash")
		), patch.object(
			indexer, "_build_chunk_data", lambda d, p: [{"text": "x", "chunk_index": 0}]
		), patch.object(
			indexer, "_write_parents", lambda *a: None
		), patch.object(
			indexer, "update_source_stats"
		), patch.object(indexer, "now_datetime", lambda: 0), patch.object(indexer, "record_embedding_usage", create=True), patch.object(
			indexer, "pop_usage", lambda: None, create=True
		), patch("huf.ai.knowledge.hooks.recompute_source_status"):
			out = indexer.process_knowledge_input("KI-1")
		self.job = "finished"
		return out


class TestEditDuringIndexing(unittest.TestCase):
	def setUp(self):
		self.w = World()

	def test_edit_mid_run_reindexes_after_finish(self):
		w = self.w
		eds = []
		w.backend.add_chunks.side_effect = lambda c: (eds.append(w.user_edits()), 2)[1]
		with patch.object(r, "frappe", w.fake), patch("huf.ai.runtime.queues.frappe", w.fake):
			out = w.run()
		self.assertEqual(out["status"], "success")
		eds[0].queue_processing.assert_not_called()  # deduplicate would have dropped it
		w.fake.enqueue.assert_called_once()
		self.assertEqual(w.fake.enqueue.call_args.kwargs["job_id"], "process_input_KI-1_rerun1")
		self.assertEqual(w.row["status"], "Pending")  # the edit is waiting to be indexed
		self.assertNotIn("knowledge_input_rerun:KI-1", w.cache.d)
		self.assertNotIn("knowledge_index_SRC", w.cache.d)  # lock released
		w.source.save.assert_called()  # source never flagged Error
		self.assertNotEqual(w.source.status, "Error")

	def test_no_edit_ends_indexed_without_rerun(self):
		out = self.w.run()
		self.assertEqual(out["status"], "success")
		self.assertEqual(self.w.row["status"], "Indexed")
		self.w.fake.enqueue.assert_not_called()

	def test_edit_while_queued_needs_no_rerun(self):
		w = self.w
		w.job = r.JobStatus.QUEUED
		with patch.object(r, "frappe", w.fake), patch("huf.ai.runtime.queues.frappe", w.fake):
			ed = w.user_edits()
		ed.queue_processing.assert_not_called()
		w.run()  # the queued job reads the edited row itself
		w.fake.enqueue.assert_not_called()
		self.assertEqual(w.row["status"], "Indexed")

	def test_edit_before_processing_save_frees_lock_and_reruns(self):
		w = self.w
		orig = w._get_doc

		def get_doc(dt, name):
			d = orig(dt, name)
			if dt == "Knowledge Input":
				with patch.object(r, "frappe", w.fake), patch("huf.ai.runtime.queues.frappe", w.fake):
					w.job = r.JobStatus.STARTED
					w.user_edits()  # lands between get_doc and the Processing save
			return d

		w.fake.get_doc.side_effect = get_doc
		out = w.run()
		self.assertEqual(out["status"], "edited")
		self.assertNotIn("knowledge_index_SRC", w.cache.d)  # rerun must not wait on a leaked lock
		w.fake.enqueue.assert_called_once()
		self.assertNotEqual(w.source.status, "Error")


if __name__ == "__main__":
	unittest.main()
