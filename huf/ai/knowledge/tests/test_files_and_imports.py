# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Data lifecycle: deleting a source removes its uploaded files, one bad file does not
fail an import, and re-uploading the same content is not added twice.
Bench-less: frappe is mocked."""

import os
import tempfile
import unittest
import zipfile
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from huf.ai.knowledge import bulk_materialize
from huf.ai.knowledge.ingestion import bulk_dedupe
from huf.ai.knowledge.ingestion import file_cleanup
from huf.ai.knowledge.sources import scanners, teardown
from huf.ai.knowledge.sources.file_checks import unusable_reason
from huf.ai.knowledge.sources.safety import Limits, expand_zip

EVIDENCE = "/home/ubuntu/Code/Huf/huf-worktrees/rag-evidence/real-llm"
FILES100 = f"{EVIDENCE}/WF6/WF6-SCALE/corpus/files100.zip"
NC_ZIP = f"{EVIDENCE}/VERIFY/VC-SCALE/zipx/nc.zip"


class TestUnusableReason(unittest.TestCase):
	def test_empty_is_no_text(self):
		self.assertEqual(unusable_reason("a.txt", b""), "No Text")

	def test_fake_pdf_is_damaged(self):
		self.assertEqual(unusable_reason("renamed.pdf", b"MZ\x90\x00exe"), "Damaged")

	def test_real_pdf_header_ok(self):
		self.assertIsNone(unusable_reason("a.pdf", b"%PDF-1.7 rest"))

	def test_fake_office_is_damaged(self):
		self.assertEqual(unusable_reason("a.docx", b"hello"), "Damaged")
		self.assertIsNone(unusable_reason("a.docx", b"PK\x03\x04..."))

	def test_text_ok(self):
		self.assertIsNone(unusable_reason("a.md", b"# hi"))


class TestScanIsolation(unittest.TestCase):
	def _ctx(self):
		ctx = scanners.ScanContext("ING-1", "SRC", Limits())
		ctx._beat = lambda: None  # no DB heartbeat
		return ctx

	def _add(self, ctx, name, content):
		with patch.object(scanners, "make_private_file") as mk, patch.object(ctx, "_beat"):
			mk.return_value = NS(name=f"F-{name}", file_url=f"/private/files/{name}")
			ctx.add_content(f"k/{name}", name, content)

	def test_fake_and_empty_become_skips_and_good_files_continue(self):
		ctx = self._ctx()
		self._add(ctx, "good.md", b"# hi")
		self._add(ctx, "corrupt.pdf", b"0123456789")
		self._add(ctx, "empty.txt", b"")
		self._add(ctx, "good2.md", b"# two")
		reasons = [e.get("skip_reason") for e in ctx.entries]
		self.assertEqual(reasons, [None, "Damaged", "No Text", None])

	def test_store_failure_skips_only_that_file(self):
		ctx = self._ctx()
		with patch.object(scanners, "make_private_file", side_effect=[Exception("Stream has ended unexpectedly"), NS(name="F2", file_url="/u")]), patch.object(ctx, "_beat"):
			ctx.add_content("a.pdf", "a.pdf", b"%PDF-1.4 truncated")
			ctx.add_content("b.md", "b.md", b"# ok")
		self.assertEqual([e.get("skip_reason") for e in ctx.entries], ["Damaged", None])
		self.assertNotIn("Stream", str(ctx.entries))

	def test_unreadable_local_file_is_skipped(self):
		ctx = self._ctx()
		ctx.add_local("gone.md", "gone.md", "/nonexistent/gone.md", 5)
		self.assertEqual(ctx.entries[0]["skip_reason"], "Damaged")

	def test_private_upload_empty_is_skipped(self):
		ctx = self._ctx()
		doc = NS(file_name="x.md", name="F1", file_size=0, is_private=1, file_url="/private/files/x.md", get_content=lambda: b"")
		scanners.scan_file_doc(ctx, doc)
		self.assertEqual(ctx.entries[0]["skip_reason"], "No Text")


class TestZipFixtures(unittest.TestCase):
	def _expand(self, path):
		with tempfile.TemporaryDirectory() as tmp:
			res = expand_zip(path, os.path.join(tmp, "out"), Limits())
			return [(f.rel.rsplit("/", 1)[-1], f.size, f.path is not None) for f in res.files]

	def test_files100_scans_fully_and_bad_members_are_filtered_by_checks(self):
		if not os.path.exists(FILES100):
			self.skipTest("fixture missing")
		with tempfile.TemporaryDirectory() as tmp:
			res = expand_zip(FILES100, os.path.join(tmp, "out"), Limits())
			ctx = scanners.ScanContext("ING", "SRC", Limits())
			with patch.object(scanners, "make_private_file") as mk, patch.object(ctx, "_beat"):
				mk.side_effect = lambda s, n, c: NS(name=f"F-{n}", file_url=f"/p/{n}")
				scanners._add_expanded(ctx, res)
		skipped = {e["external_key"].rsplit("/", 1)[-1]: e["skip_reason"] for e in ctx.entries if e.get("skip_reason")}
		self.assertEqual(skipped.get("corrupt.pdf"), "Damaged")
		self.assertEqual(skipped.get("renamed.pdf"), "Damaged")
		self.assertEqual(skipped.get("empty1.txt"), "No Text")
		self.assertGreater(len([e for e in ctx.entries if not e.get("skip_reason")]), 80)

	def test_nc_zip_empty_members_skipped(self):
		if not os.path.exists(NC_ZIP):
			self.skipTest("fixture missing")
		with tempfile.TemporaryDirectory() as tmp:
			res = expand_zip(NC_ZIP, os.path.join(tmp, "out"), Limits())
			ctx = scanners.ScanContext("ING", "SRC", Limits())
			with patch.object(scanners, "make_private_file") as mk, patch.object(ctx, "_beat"):
				mk.side_effect = lambda s, n, c: NS(name=f"F-{n}", file_url=f"/p/{n}")
				scanners._add_expanded(ctx, res)
		reasons = [e.get("skip_reason") for e in ctx.entries if "empty" in e["external_key"]]
		self.assertEqual(reasons, ["No Text", "No Text"])

	def test_corrupt_zip_member_is_skipped_not_fatal(self):
		with tempfile.TemporaryDirectory() as tmp:
			zp = os.path.join(tmp, "c.zip")
			with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
				zf.writestr("a.md", "# fine " * 50)
				zf.writestr("b.md", "# damaged " * 400)
				zf.writestr("c.md", "# fine too " * 50)
			raw = bytearray(open(zp, "rb").read())
			i = raw.find(b"b.md") + 4 + 6  # inside b.md's compressed data
			for k in range(i, i + 20):
				raw[k] ^= 0xFF
			open(zp, "wb").write(raw)
			res = expand_zip(zp, os.path.join(tmp, "out"), Limits())
		by = {f.rel: f.skip_reason for f in res.files}
		self.assertEqual(by["b.md"], "Damaged")
		self.assertIsNone(by["a.md"])
		self.assertIsNone(by["c.md"])


class TestCrossBatchDedupe(unittest.TestCase):
	def test_already_added_queries_live_rows_of_same_source(self):
		fr = MagicMock()
		db = fr.db
		with patch.object(bulk_dedupe, "frappe", fr):
			db.exists.return_value = "KI-1"
			self.assertTrue(bulk_dedupe.already_added("SRC", "ab" * 32))
			flt = db.exists.call_args[0][1]
		self.assertEqual(flt["knowledge_source"], "SRC")
		self.assertEqual(flt["external_checksum"], "ab" * 32)
		self.assertNotIn("Error", flt["status"][1])

	def test_no_checksum_never_duplicate(self):
		fr = MagicMock()
		fr.db.exists.return_value = "KI-1"  # would say duplicate if it were asked
		with patch.object(bulk_dedupe, "frappe", fr):
			self.assertFalse(bulk_dedupe.already_added("SRC", None))
		fr.db.exists.assert_not_called()

	def _run(self, already):
		inserted = []
		entry = {"file": "F1", "file_url": "/p/a", "external_key": "upload://F1", "checksum": "cd" * 32}
		with (
			patch.object(bulk_materialize, "frappe") as fr,
			patch.object(bulk_materialize, "already_added", return_value=already),
			patch.object(bulk_materialize, "_insert_input", side_effect=lambda *a, **k: inserted.append(k)),
		):
			fr.flags = MagicMock()
			fr.db.get_value.side_effect = lambda dt, flt, *a, **k: "SRC" if dt == "Knowledge Ingestion" else None
			stats = bulk_materialize.materialize("ING", [entry])
		return stats, inserted

	def test_same_content_in_later_batch_is_skipped_as_duplicate(self):
		stats, inserted = self._run(True)
		self.assertEqual(stats["skipped_duplicate"], 1)
		self.assertEqual(inserted[0]["skip_reason"], "Duplicate")

	def test_new_content_is_created(self):
		stats, inserted = self._run(False)
		self.assertEqual(stats["created"], 1)
		self.assertEqual(inserted[0].get("skip_reason"), None)


class TestFileCleanup(unittest.TestCase):
	URL = "/private/files/doc1.md"

	def _frappe(self, inputs, files, other_input=False, other_files=()):
		def get_all(doctype, filters=None, fields=None, pluck=None):
			if doctype == "Knowledge Input":
				return inputs
			if "name" in (filters or {}):
				return list(other_files)
			return files

		fr = MagicMock()
		fr.get_all.side_effect = get_all
		fr.db.exists.return_value = other_input
		return fr

	def _file(self, name="F1", kind="Knowledge Input", target="KI-1", url=URL):
		return NS(name=name, file_url=url, attached_to_doctype=kind, attached_to_name=target)

	def collect(self, **kw):
		inputs = kw.pop("inputs", [NS(name="KI-1", file=self.URL)])
		files = kw.pop("files", [self._file()])
		with patch.object(file_cleanup, "frappe", self._frappe(inputs, files, **kw)):
			return file_cleanup.collect_input_files("SRC")

	def test_collects_input_attached_private_file(self):
		self.assertEqual(self.collect(), ["F1"])

	def test_collects_file_attached_to_source(self):
		self.assertEqual(self.collect(files=[self._file(kind="Knowledge Source", target="SRC")]), ["F1"])

	def test_ignores_file_attached_to_a_different_source(self):
		self.assertEqual(self.collect(files=[self._file(kind="Knowledge Source", target="OTHER")]), [])

	def test_other_source_usage_is_checked_against_this_source_only(self):
		fr = self._frappe([NS(name="KI-1", file=self.URL)], [self._file()])
		with patch.object(file_cleanup, "frappe", fr):
			file_cleanup.collect_input_files("SRC")
		flt = fr.db.exists.call_args[0][1]
		self.assertEqual(flt, {"file": self.URL, "knowledge_source": ("!=", "SRC")})

	def test_ignores_file_attached_elsewhere(self):
		self.assertEqual(self.collect(files=[self._file(kind="User", target="x")]), [])
		self.assertEqual(self.collect(files=[self._file(target="KI-OTHER")]), [])

	def test_keeps_file_used_by_another_source(self):
		self.assertEqual(self.collect(other_input=True), [])

	def test_keeps_file_shared_with_another_file_doc(self):
		self.assertEqual(self.collect(other_files=["F9"]), [])

	def test_no_inputs_no_files(self):
		self.assertEqual(self.collect(inputs=[]), [])

	def test_filters_private_only(self):
		fr = self._frappe([NS(name="KI-1", file=self.URL)], [self._file()])
		with patch.object(file_cleanup, "frappe", fr):
			file_cleanup.collect_input_files("SRC")
		file_filters = [c for c in fr.get_all.call_args_list if c[0][0] == "File"][0][1]["filters"]
		self.assertEqual(file_filters["is_private"], 1)

	def test_delete_files_uses_delete_doc_and_never_raises(self):
		fr = MagicMock()
		fr.delete_doc.side_effect = [Exception("disk"), None]
		with patch.object(file_cleanup, "frappe", fr):
			file_cleanup.delete_files(["F1", "F2"])
		self.assertEqual([c[0][1] for c in fr.delete_doc.call_args_list], ["F1", "F2"])
		fr.log_error.assert_called_once()

	def test_delete_dependents_collects_before_delete_then_removes_files(self):
		order = []
		fr = MagicMock()
		fr.db.delete.side_effect = lambda *a, **k: order.append(("db.delete", a[0]))
		with (
			patch.object(teardown, "frappe", fr),
			patch.object(file_cleanup, "collect_input_files", side_effect=lambda n: order.append("collect") or ["F1"]),
			patch.object(file_cleanup, "delete_files", side_effect=lambda f: order.append(("files", f))),
		):
			teardown.delete_dependents("SRC")
		self.assertEqual(order[0], "collect")
		self.assertEqual(order[-1], ("files", ["F1"]))
		self.assertEqual(order[1][0], "db.delete")

	def test_collect_failure_does_not_block_delete(self):
		fr = MagicMock()
		with patch.object(teardown, "frappe", fr), patch.object(file_cleanup, "collect_input_files", side_effect=Exception("x")):
			teardown.delete_dependents("SRC")
		self.assertEqual(fr.db.delete.call_count, 3)


if __name__ == "__main__":
	unittest.main()
