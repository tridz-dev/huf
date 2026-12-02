"""Editing a Knowledge Input's content re-indexes it; worker updates do not."""

import types
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge.lifecycle import reindex_on_edit as r


def _doc(before, **now):
	d = MagicMock()
	d.is_new.return_value = False
	d.flags = types.SimpleNamespace(get=lambda k, default=None: getattr(d.flags, k, default))
	cur = dict(before)
	cur.update(now)
	d.get.side_effect = cur.get
	b = MagicMock()
	b.get.side_effect = before.get
	d.get_doc_before_save.return_value = b
	return d


BASE = {"text": "old", "url": None, "file": None, "title": "T", "input_type": "Text", "status": "Indexed"}


class TestReindexOnEdit(unittest.TestCase):
	def setUp(self):
		p = patch.object(r.frappe, "flags", types.SimpleNamespace(huf_bulk_ingestion=False))
		p.start()
		self.addCleanup(p.stop)
		q = patch.object(r, "get_job_status", return_value=None)
		q.start()
		self.addCleanup(q.stop)

	def test_text_edit_queues_once(self):
		d = _doc(BASE, text="new")
		r.mark_updating(d)
		self.assertEqual(d.status, "Pending")
		self.assertIsNone(d.error_message)
		r.queue_if_edited(d)
		r.queue_if_edited(d)
		self.assertEqual(d.queue_processing.call_count, 1)

	def test_status_only_update_queues_nothing(self):
		d = _doc(BASE, status="Processing")
		r.mark_updating(d)
		r.queue_if_edited(d)
		d.queue_processing.assert_not_called()

	def test_title_rename_reindexes(self):
		d = _doc(BASE, title="Renamed")
		r.mark_updating(d)
		r.queue_if_edited(d)
		d.queue_processing.assert_called_once()

	def test_new_doc_not_handled_here(self):
		d = _doc(BASE, text="x")
		d.is_new.return_value = True
		r.mark_updating(d)
		r.queue_if_edited(d)
		d.queue_processing.assert_not_called()

	def test_bulk_flag_skips_queue(self):
		d = _doc(BASE, text="new")
		r.mark_updating(d)
		with patch.object(r.frappe, "flags", MagicMock(huf_bulk_ingestion=True)):
			r.queue_if_edited(d)
		d.queue_processing.assert_not_called()

	def test_worker_status_writes_never_requeue(self):
		# The indexer saves the doc Processing -> Indexed (and Error on failure);
		# each save runs validate + on_update with the content untouched.
		state = dict(BASE, status="Pending")
		for status in ("Processing", "Indexed", "Error"):
			d = _doc(state, status=status, chunks_created=3, error_message=None)
			r.mark_updating(d)
			r.queue_if_edited(d)
			d.queue_processing.assert_not_called()
			self.assertFalse(getattr(d.flags, "huf_reindex", False))
			state = dict(state, status=status)


class FakeCache:
	def __init__(self):
		self.d = {}

	def set_value(self, k, v, expires_in_sec=None):
		self.d[k] = v

	def get_value(self, k):
		return self.d.get(k)

	def delete_value(self, k):
		self.d.pop(k, None)


class TestEditWhileRunning(unittest.TestCase):
	def setUp(self):
		self.cache = FakeCache()
		self.enq = MagicMock()
		for p in (
			patch.object(r.frappe, "flags", types.SimpleNamespace(huf_bulk_ingestion=False)),
			patch.object(r.frappe, "cache", lambda: self.cache),
			patch.object(r.frappe, "enqueue", self.enq),
			patch.object(r.frappe, "db", MagicMock()),
		):
			p.start()
			self.addCleanup(p.stop)

	def _edit(self, running):
		d = _doc(BASE, text="new")
		d.name = "KI-1"
		r.mark_updating(d)
		with patch.object(r, "get_job_status", return_value=r.JobStatus.STARTED if running else None):
			r.queue_if_edited(d)
		return d

	def test_edit_while_running_sets_flag_and_queues_nothing(self):
		d = self._edit(True)
		d.queue_processing.assert_not_called()
		self.assertTrue(self.cache.get_value("knowledge_input_rerun:KI-1"))

	def test_edit_while_idle_queues_normally(self):
		d = self._edit(False)
		d.queue_processing.assert_called_once()
		self.assertIsNone(self.cache.get_value("knowledge_input_rerun:KI-1"))

	def test_completion_with_flag_requeues_once(self):
		self.cache.set_value("knowledge_input_rerun:KI-1", 1)
		self.assertTrue(r.finish_or_rerun("KI-1"))
		self.assertEqual(self.enq.call_count, 1)
		self.assertIsNone(self.cache.get_value("knowledge_input_rerun:KI-1"))
		self.assertFalse(r.finish_or_rerun("KI-1"))
		self.assertEqual(self.enq.call_count, 1)

	def test_completion_without_flag_does_nothing(self):
		self.assertFalse(r.finish_or_rerun("KI-1"))
		self.enq.assert_not_called()

	def test_rerun_job_id_differs_from_running_job(self):
		self.cache.set_value("knowledge_input_rerun:KI-1", 1)
		r.finish_or_rerun("KI-1")
		self.assertNotEqual(self.enq.call_args.kwargs["job_id"], "process_input_KI-1")

	def test_rerun_cap(self):
		for _ in range(3):
			self.cache.set_value("knowledge_input_rerun:KI-1", 1)
			self.assertTrue(r.finish_or_rerun("KI-1"))
		self.cache.set_value("knowledge_input_rerun:KI-1", 1)
		self.assertFalse(r.finish_or_rerun("KI-1"))
		self.assertEqual(self.enq.call_count, 3)
		self.assertIsNone(self.cache.get_value("knowledge_input_rerun:KI-1"))

	def test_timestamp_mismatch_is_edit_conflict(self):
		self.assertTrue(r.is_edit_conflict(r.frappe.TimestampMismatchError("x")))
		self.assertFalse(r.is_edit_conflict(ValueError("x")))

	def test_conflict_requeues_without_flagging_source(self):
		doc = MagicMock()
		doc.name = "KI-1"
		r.handle_edit_conflict(doc)
		self.assertEqual(self.enq.call_count, 1)
		doc.save.assert_not_called()


if __name__ == "__main__":
	unittest.main()
