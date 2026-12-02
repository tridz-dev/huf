"""Editing a Knowledge Input's content re-indexes it; worker updates do not."""

import types
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import reindex_on_edit as r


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


if __name__ == "__main__":
	unittest.main()
