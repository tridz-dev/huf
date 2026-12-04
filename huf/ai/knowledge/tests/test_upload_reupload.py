# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Re-upload of a same-named file: replace on new content, no-op on same content,
stale chunks removed from the real backend. Needs a live bench."""

import hashlib
import unittest

import frappe
from frappe.utils.file_manager import get_content_hash

from huf.ai.knowledge.backends import get_backend
from huf.ai.knowledge.bulk_materialize import materialize

from huf.ai.knowledge.ingestion import upload_identity
from huf.ai.knowledge.indexer import _build_backend_config
from huf.ai.knowledge.sources.scanners import ScanContext, load_limits, scan_file_doc, scan_upload


def _sha(text):
	return hashlib.sha256(text.encode()).hexdigest()


class TestUploadReupload(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.name = f"rag-up-{frappe.generate_hash(length=12)}"
		self.filename = f"{self.name}.txt"
		self.files = []
		self.src = frappe.get_doc(
			{"doctype": "Knowledge Source", "source_name": self.name, "knowledge_type": "sqlite_fts",
			 "scope": "Site", "storage_mode": "Frappe File"}
		).insert(ignore_permissions=True)
		self.ing = frappe.get_doc(
			{"doctype": "Knowledge Ingestion", "knowledge_source": self.name, "source_kind": "Upload"}
		).insert(ignore_permissions=True)
		frappe.db.commit()

	def tearDown(self):
		frappe.db.rollback()
		for dt in ("Knowledge Input", "Knowledge Ingestion"):
			frappe.db.delete(dt, {"knowledge_source": self.name})
		frappe.db.delete("Knowledge Source", {"name": self.name})
		for name in self.files:
			frappe.delete_doc("File", name, ignore_permissions=True)
		frappe.db.commit()

	def _file(self, content, filename):
		doc = frappe.get_doc(
			{"doctype": "File", "file_name": filename, "content": content, "is_private": 1}
		).insert(ignore_permissions=True)
		self.files.append(doc.name)
		return doc

	def _entry(self, content, *, filename=None, use_client_name=True):
		filename = filename or self.filename
		doc = self._file(content, filename)
		ctx = ScanContext(self.ing.name, self.name, load_limits(frappe.conf))
		ref = {"file": doc.name, "client_filename": filename} if use_client_name else doc.name
		scan_upload(ctx, {"files": [ref]})
		(entry,) = ctx.entries
		self.assertNotIn("skip_reason", entry)
		return entry

	def _backend(self):
		src = frappe.get_doc("Knowledge Source", self.name)
		b = get_backend(src.knowledge_type)()
		b.initialize(src.name, _build_backend_config(src))
		return b

	def _inputs(self):
		return frappe.get_all("Knowledge Input", filters={"knowledge_source": self.name}, fields=["name", "status", "skip_reason", "external_checksum"])

	def _index(self, row_name, text):
		self._backend().add_chunks([{"input_id": row_name, "input_type": "File", "source_title": "n",
			"chunk_index": 0, "text": text, "char_start": 0, "char_end": len(text), "metadata": {}}])
		frappe.db.set_value("Knowledge Input", row_name, {"status": "Indexed", "chunks_created": 1})

	def test_new_content_replaces_row_and_purges_stale_chunks(self):
		materialize(self.ing.name, [self._entry("zebra alpha")])
		(row,) = self._inputs()
		self._index(row.name, "zebra alpha")
		self.assertTrue(self._backend().search("zebra"))
		stats = materialize(self.ing.name, [self._entry("giraffe beta")])
		rows = self._inputs()
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].status, "Pending")
		self.assertEqual(rows[0].external_checksum, _sha("giraffe beta"))
		self.assertEqual(stats["reused"], 1)
		self.assertFalse(self._backend().search("zebra"), "stale chunks must be gone")

	def test_replace_removes_stale_parent_chunks(self):
		from huf.ai.knowledge import parent_store

		materialize(self.ing.name, [self._entry("zebra alpha")])
		(row,) = self._inputs()
		self._index(row.name, "zebra alpha")
		parent_store.write_parents(
			self.name, row.name,
			[{"parent_id": f"{row.name}-p0", "parent_index": 0, "char_start": 0, "char_end": 11, "text": "zebra alpha"}],
		)
		self.assertEqual(frappe.db.count("Knowledge Parent Chunk", {"knowledge_input": row.name}), 1)
		materialize(self.ing.name, [self._entry("giraffe beta")])
		self.assertEqual(frappe.db.count("Knowledge Parent Chunk", {"knowledge_input": row.name}), 0)

	def test_same_content_is_noop(self):
		materialize(self.ing.name, [self._entry("same text")])
		(row,) = self._inputs()
		self._index(row.name, "same text")
		stats = materialize(self.ing.name, [self._entry("same text")])
		rows = self._inputs()
		self.assertEqual(len(rows), 1)
		self.assertEqual(stats["skipped_unchanged"], 1)
		self.assertTrue(self._backend().search("same"), "chunks untouched")

	def test_legacy_docname_row_is_adopted_by_file_name(self):
		e = self._entry("old body")
		legacy = dict(e, external_key=f"upload://{e['file']}")
		materialize(self.ing.name, [legacy])
		(row,) = self._inputs()
		frappe.db.set_value("Knowledge Input", row.name, {"file_name": self.filename, "status": "Indexed"})
		self._index(row.name, "old body")
		replacement = self._entry("new body")
		self.assertNotEqual(e["file_url"], replacement["file_url"])
		materialize(self.ing.name, [replacement])
		rows = self._inputs()
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].name, row.name)
		self.assertEqual(frappe.db.get_value("Knowledge Input", row.name, "external_key"), f"upload-name://{self.filename}")
		self.assertEqual(frappe.db.get_value("Knowledge Input", row.name, "file"), replacement["file_url"])
		self.assertFalse(self._backend().search("old"))

	def test_string_reference_adopts_legacy_row_after_ordinary_collision(self):
		first = self._entry(f"v1 body {self.name}", use_client_name=False)
		materialize(self.ing.name, [dict(first, external_key=f"upload://{first['file']}")])
		(row,) = self._inputs()
		frappe.db.set_value("Knowledge Input", row.name, "file_name", self.filename)
		self._index(row.name, "v1 body")
		replacement = f"v2 body {self.name}"
		second = self._entry(replacement, use_client_name=False)
		self.assertEqual(frappe.db.get_value("File", second["file"], "file_name"), self._collision_name(replacement))
		materialize(self.ing.name, [second])
		(updated,) = self._inputs()
		self.assertEqual(updated.name, row.name)
		self.assertEqual(updated.external_checksum, _sha(replacement))
		self.assertFalse(self._backend().search("v1"))

	def _collision_name(self, content):
		return f"{self.filename[:-4]}{get_content_hash(content)[-6:]}.txt"

	def test_explicit_filename_preserves_genuine_hash_suffix(self):
		materialize(self.ing.name, [self._entry(f"old content {self.name}")])
		(row,) = self._inputs()
		self._index(row.name, "old content")
		content = f"distinct content {self.name}"
		filename = self._collision_name(content)
		entry = self._entry(content, filename=filename)
		self.assertEqual(frappe.db.get_value("File", entry["file"], "file_name"), filename)
		self.assertEqual(entry["external_key"], f"upload-name://{filename}")
		materialize(self.ing.name, [entry])
		self.assertEqual(len(self._inputs()), 2)
		self.assertTrue(self._backend().search("old"))

	def test_explicit_filename_reuses_row_after_second_collision(self):
		materialize(self.ing.name, [self._entry(f"old content {self.name}")])
		(row,) = self._inputs()
		self._index(row.name, "old content")
		replacement = f"replacement content {self.name}"
		filename = self._collision_name(replacement)
		self._file(f"occupies the hash-suffixed path {self.name}", filename)
		entry = self._entry(replacement)
		stored = frappe.db.get_value("File", entry["file"], "file_name")
		self.assertNotIn(stored, {self.filename, filename})
		self.assertEqual(entry["external_key"], f"upload-name://{self.filename}")
		materialize(self.ing.name, [entry])
		(updated,) = self._inputs()
		self.assertEqual(updated.name, row.name)
		self.assertEqual(updated.external_checksum, _sha(replacement))
		self.assertFalse(self._backend().search("old"))


	def test_long_client_name_is_reused_by_file_only_scan(self):
		# The live site's File.file_name field is limited to 140 characters.
		# Exercise the scanner with a long stored name while using real file bytes.
		filename = self.name.ljust(241, "x") + ".txt"
		original = self._file(f"old content {self.name}", self.filename)
		ctx = ScanContext(self.ing.name, self.name, load_limits(frappe.conf))
		scan_file_doc(ctx, original, client_filename=filename)
		materialize(self.ing.name, ctx.entries)
		(row,) = self._inputs()
		self._index(row.name, "old content")
		content = f"new content {self.name}"
		replacement = self._file(content, self.filename)
		replacement.file_name = filename
		ctx = ScanContext(self.ing.name, self.name, load_limits(frappe.conf))
		scan_file_doc(ctx, replacement)
		materialize(self.ing.name, ctx.entries)
		(updated,) = self._inputs()
		self.assertEqual(updated.name, row.name)
		self.assertEqual(updated.external_checksum, _sha(content))
		self.assertFalse(self._backend().search("old"))


class TestOriginalFileName(unittest.TestCase):
	def test_strips_collision_suffix_matching_content_hash(self):
		self.assertEqual(upload_identity.original_file_name("notes1f37ea.txt", "x" * 10 + "1f37ea"), "notes.txt")

	def test_keeps_names_without_matching_suffix(self):
		self.assertEqual(upload_identity.original_file_name("notes1f37ea.txt", "a" * 16), "notes1f37ea.txt")
		self.assertEqual(upload_identity.original_file_name("notes.txt", "a" * 16), "notes.txt")
		self.assertEqual(upload_identity.original_file_name("notes.txt", None), "notes.txt")
		self.assertIsNone(upload_identity.original_file_name(None, "abc123"))
