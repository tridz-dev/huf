# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Re-upload of a same-named file: replace on new content, no-op on same content,
stale chunks removed from the real backend. Needs a live bench."""

import hashlib
import unittest

import frappe

from huf.ai.knowledge.backends import get_backend
from huf.ai.knowledge.bulk_materialize import materialize
from huf.ai.knowledge.indexer import _build_backend_config
from huf.ai.knowledge.ingestion import upload_identity


def _sha(text):
	return hashlib.sha256(text.encode()).hexdigest()


class TestUploadReupload(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.name = f"rag-up-{frappe.generate_hash(length=6)}"
		self.src = frappe.get_doc(
			{"doctype": "Knowledge Source", "source_name": self.name, "knowledge_type": "sqlite_fts",
			 "scope": "Site", "storage_mode": "Frappe File"}
		).insert(ignore_permissions=True)
		self.ing = frappe.get_doc(
			{"doctype": "Knowledge Ingestion", "knowledge_source": self.name, "source_kind": "Upload"}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		self._files = []

	def tearDown(self):
		# Rollback restores rows but not files already written to disk; remove
		# those first so a later run never hits Frappe's rename-on-collision
		# path unless a test forces it.
		for n in self._files:
			try:
				if frappe.db.exists("File", n):
					frappe.delete_doc("File", n, force=1, ignore_permissions=True)
			except Exception:
				pass
		frappe.db.rollback()
		for dt in ("Knowledge Input", "Knowledge Ingestion"):
			frappe.db.delete(dt, {"knowledge_source": self.name})
		frappe.db.delete("Knowledge Source", {"name": self.name})
		frappe.db.commit()

	def _file(self, content):
		f = frappe.get_doc(
			{"doctype": "File", "file_name": "notes.txt", "content": content, "is_private": 1}
		).insert(ignore_permissions=True)
		self._files.append(f.name)
		return f

	def _entry(self, content):
		f = self._file(content)
		return {"file": f.name, "file_url": f.file_url,
			"external_key": upload_identity.upload_key("notes.txt", f.name), "checksum": _sha(content)}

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
		frappe.db.set_value("Knowledge Input", row.name, {"file_name": "notes.txt", "status": "Indexed"})
		self._index(row.name, "old body")
		materialize(self.ing.name, [self._entry("new body")])
		rows = self._inputs()
		self.assertEqual(len(rows), 1)
		self.assertEqual(frappe.db.get_value("Knowledge Input", row.name, "external_key"), "upload-name://notes.txt")
		self.assertFalse(self._backend().search("old"))

	def test_legacy_row_is_adopted_when_frappe_renamed_the_new_file(self):
		# A second same-named file with other content is stored by Frappe as
		# notes<hash>.txt; identity must still be the uploaded name.
		first = self._entry("v1 body")
		materialize(self.ing.name, [dict(first, external_key=f"upload://{first['file']}")])
		(row,) = self._inputs()
		frappe.db.set_value("Knowledge Input", row.name, {"file_name": "notes.txt", "status": "Indexed"})
		f2 = frappe.get_doc(
			{"doctype": "File", "file_name": "notes.txt", "content": "v2 body", "is_private": 1}
		).insert(ignore_permissions=True)
		self._files.append(f2.name)
		name = upload_identity.original_file_name(f2.file_name, f2.content_hash)
		self.assertEqual(name, "notes.txt")
		self.assertEqual(
			upload_identity.adopt_legacy_row(self.name, upload_identity.upload_key(name, f2.name), f2.name),
			row.name,
		)


class TestOriginalFileName(unittest.TestCase):
	def test_strips_collision_suffix_matching_content_hash(self):
		self.assertEqual(upload_identity.original_file_name("notes1f37ea.txt", "x" * 10 + "1f37ea"), "notes.txt")

	def test_keeps_names_without_matching_suffix(self):
		self.assertEqual(upload_identity.original_file_name("notes1f37ea.txt", "a" * 16), "notes1f37ea.txt")
		self.assertEqual(upload_identity.original_file_name("notes.txt", "a" * 16), "notes.txt")
		self.assertEqual(upload_identity.original_file_name("notes.txt", None), "notes.txt")
		self.assertIsNone(upload_identity.original_file_name(None, "abc123"))
