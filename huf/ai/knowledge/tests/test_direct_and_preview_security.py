"""Bench tests: Web/Text ingestion records, scheduled re-crawl, preview file isolation (RAG-D2)."""

import unittest
from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from huf.ai.knowledge.api import preview
from huf.ai.knowledge.ingestion import direct

ON_BENCH = (
	bool(getattr(frappe, "db", None))
	and hasattr(frappe, "get_doc")
	and not hasattr(frappe.get_doc, "assert_called")
)


def _user(email, role):
	if frappe.db.exists("User", email):
		return email
	frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": email.split("@")[0],
			"send_welcome_email": 0,
			"roles": [{"role": role}],
		}
	).insert(ignore_permissions=True)
	frappe.db.commit()
	return email


class _Base(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		if not frappe.db:
			raise unittest.SkipTest("needs a bench")  # noqa: TRY003
		frappe.set_user("Administrator")
		cls.source = frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": f"rag-d2-{frappe.generate_hash(length=6)}",
				"knowledge_type": "sqlite_fts",
				"scope": "Site",
				"storage_mode": "Frappe File",
			}
		).insert(ignore_permissions=True)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		# record_direct_ingestion commits, so clean up explicitly.
		for dt in ("Knowledge Input", "Knowledge Ingestion"):
			for name in frappe.get_all(dt, filters={"knowledge_source": cls.source.name}, pluck="name"):
				frappe.delete_doc(dt, name, force=1, ignore_permissions=True)
		frappe.delete_doc("Knowledge Source", cls.source.name, force=1, ignore_permissions=True)
		for email in ("rag-d2-alice@example.com", "rag-d2-bob@example.com"):
			if frappe.db.exists("User", email):
				frappe.delete_doc("User", email, force=1, ignore_permissions=True)
		frappe.db.commit()

	def _input(self, **kw):
		doc = {
			"doctype": "Knowledge Input",
			"knowledge_source": self.source.name,
			"input_type": "URL",
			"url": "https://example.com/a",
		}
		doc.update(kw)
		return frappe.get_doc(doc).insert(ignore_permissions=True)


class TestResync(_Base):
	def test_due_and_not_due_and_disabled(self):
		old = now_datetime() - timedelta(days=2)
		due = self._input(resync_frequency="Daily", url="https://example.com/due")
		fresh = self._input(resync_frequency="Daily", url="https://example.com/fresh")
		never = self._input(url="https://example.com/never")
		weekly = self._input(resync_frequency="Weekly", url="https://example.com/weekly")
		frappe.db.set_value("Knowledge Input", due.name, {"processed_at": old, "status": "Indexed"})
		frappe.db.set_value(
			"Knowledge Input", fresh.name, {"processed_at": now_datetime(), "status": "Indexed"}
		)
		frappe.db.set_value("Knowledge Input", never.name, {"processed_at": old, "status": "Indexed"})
		frappe.db.set_value("Knowledge Input", weekly.name, {"processed_at": old, "status": "Indexed"})
		with patch.object(direct, "queue_resync") as q:
			direct.resync_due_urls()
		queued = {c.args[0] for c in q.call_args_list}
		self.assertIn(due.name, queued)
		self.assertNotIn(fresh.name, queued)
		self.assertNotIn(never.name, queued)
		self.assertNotIn(weekly.name, queued)  # 2 days < 7 days
		frappe.db.set_value("Knowledge Source", self.source.name, "disabled", 1)
		try:
			with patch.object(direct, "queue_resync") as q:
				direct.resync_due_urls()
			self.assertNotIn(due.name, {c.args[0] for c in q.call_args_list})
		finally:
			frappe.db.set_value("Knowledge Source", self.source.name, "disabled", 0)

	def test_pending_and_processing_are_not_requeued(self):
		old = now_datetime() - timedelta(days=2)
		for status in ("Pending", "Processing"):
			doc = self._input(resync_frequency="Daily", url=f"https://example.com/{status}")
			frappe.db.set_value("Knowledge Input", doc.name, {"processed_at": old, "status": status})
			with patch.object(direct, "queue_resync") as q:
				direct.resync_due_urls()
			self.assertNotIn(doc.name, {c.args[0] for c in q.call_args_list}, status)


class TestRecords(_Base):
	def test_record_written_for_url_and_failure_status(self):
		doc = self._input()
		name = direct.record_direct_ingestion(doc.name, {"status": "error", "error": "boom"})
		row = frappe.db.get_value(
			"Knowledge Ingestion", name, ["status", "source_kind", "error_message"], as_dict=True
		)
		self.assertEqual((row.status, row.source_kind, row.error_message), ("Failed", "URL", "boom"))
		self.assertEqual(frappe.db.get_value("Knowledge Input", doc.name, "ingestion"), name)

	def test_text_input_gets_text_kind_and_no_text_is_skipped(self):
		doc = self._input(input_type="Text", url=None, text="x", title="t")
		self.assertTrue(direct.mark_no_text(doc.name, {"status": "success", "chunks_created": 0}))
		self.assertEqual(frappe.db.get_value("Knowledge Input", doc.name, "skip_reason"), "No Text")
		name = direct.record_direct_ingestion(doc.name, {"status": "success", "chunks_created": 0})
		self.assertEqual(frappe.db.get_value("Knowledge Ingestion", name, "source_kind"), "Text")


class TestPreviewIsolation(_Base):
	def test_other_users_private_file_is_denied(self):
		alice = _user("rag-d2-alice@example.com", "Huf Manager")
		bob = _user("rag-d2-bob@example.com", "Huf Manager")
		frappe.set_user(alice)
		f = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "secret.txt",
				"content": b"alice secret text " * 20,
				"is_private": 1,
			}
		).insert()
		frappe.set_user(bob)
		try:
			with self.assertRaises(frappe.PermissionError):
				preview.preview_chunks(self.source.name, file=f.name)
		finally:
			frappe.set_user("Administrator")

	def test_own_file_ok_and_foreign_attachment_doctype_denied(self):
		alice = _user("rag-d2-alice@example.com", "Huf Manager")
		frappe.set_user(alice)
		try:
			own = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": "mine.txt",
					"content": b"hello world sentence. " * 30,
					"is_private": 1,
				}
			).insert()
			out = preview.preview_chunks(self.source.name, file=own.name)
			self.assertFalse(out["no_text"])
			attached = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": "u.txt",
					"content": b"user doc text " * 20,
					"is_private": 1,
					"attached_to_doctype": "User",
					"attached_to_name": alice,
				}
			).insert()
			with self.assertRaises(frappe.PermissionError):
				preview.preview_chunks(self.source.name, file=attached.name)
		finally:
			frappe.set_user("Administrator")

	def test_cached_preview_rechecks_access(self):
		alice = _user("rag-d2-alice@example.com", "Huf Manager")
		bob = _user("rag-d2-bob@example.com", "Huf Manager")
		frappe.set_user(alice)
		try:
			f = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": "cached.txt",
					"content": b"cached sentence here. " * 30,
					"is_private": 1,
				}
			).insert()
			self.assertFalse(preview.preview_chunks(self.source.name, file=f.name)["no_text"])  # seeds cache
			# Lose access without touching `modified`, so the cache key still matches.
			frappe.db.set_value("File", f.name, "owner", bob, update_modified=False)
			with patch.object(preview, "_extract_file", side_effect=AssertionError("cache should be hit")):
				with self.assertRaises(frappe.PermissionError):
					preview.preview_chunks(self.source.name, file=f.name)
		finally:
			frappe.set_user("Administrator")
