"""T1 bench DB tests for S3 and SFTP imports: real doctypes and the real sqlite_fts backend (no embeddings,
no network, no LLM). The scanner's storage calls are replaced by fakes; the queue runs inline.

Registry: knowledge.remote_backends. Run on a bench:  bench --site <site> run-tests --module
huf.ai.knowledge.tests.test_s3_sftp_ingest_db
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge import bulk_sources_api
from huf.ai.knowledge.api import connection
from huf.ai.knowledge.library.reasons import BACKEND_SETUP_FAILED
from huf.ai.knowledge.sources import sftp_client
from huf.ai.knowledge.tests import storage_fakes as fx

_QUEUE_ARGS = ("queue", "timeout", "enqueue_after_commit", "deduplicate", "job_id", "now", "at_front")
FILE_TYPE = "This file type is not supported."


def _inline_enqueue(fn, *args, **kwargs):
	"""Run the job at once, as a worker would after the request commits."""
	frappe.db.commit()
	if isinstance(fn, str):
		fn = frappe.get_attr(fn)
	return fn(*args, **{k: v for k, v in kwargs.items() if k not in _QUEUE_ARGS})


class _Base(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.name = f"kb-det-{frappe.generate_hash(length=8)}"
		frappe.get_doc(
			{"doctype": "Knowledge Source", "source_name": self.name, "knowledge_type": "sqlite_fts",
			 "scope": "Site", "storage_mode": "Frappe File"}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		self._patches = [patch("frappe.enqueue", side_effect=_inline_enqueue)]
		for p in self._patches:
			p.start()
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		for p in self._patches:
			p.stop()
		frappe.db.rollback()
		frappe.set_user("Administrator")
		files = frappe.get_all("File", filters={"attached_to_doctype": "Knowledge Source", "attached_to_name": self.name}, pluck="name")
		for dt in ("Knowledge Input", "Knowledge Ingestion"):
			frappe.db.delete(dt, {"knowledge_source": self.name})
		frappe.db.delete("Knowledge Source", {"name": self.name})
		for f in files:
			frappe.delete_doc("File", f, ignore_permissions=True, force=True)
		frappe.db.commit()

	def inputs(self):
		return {r.external_key: r for r in frappe.get_all(
			"Knowledge Input", filters={"knowledge_source": self.name},
			fields=["name", "external_key", "status", "skip_reason", "error_message", "chunks_created"])}

	def ingestion(self, name):
		return frappe.db.get_value("Knowledge Ingestion", name, ["status", "error_message", "total_items"], as_dict=True)


class TestS3Import(_Base):
	OBJECTS = [
		("a.txt", 11, b"zebra alpha"),
		("docs/b.md", 7, b"# giraffe"),
		("c.exe", 5, b"MZ"),
		("huge.txt", 80 * 1024 * 1024, b""),  # listed over the 50 MB default; never downloaded
		("zero.txt", 0, b""),
		("bad.pdf", 9, b"not a pdf"),
	]

	def _fake_s3(self, objects=None, error=None):
		import huf.ai.tools.s3 as s3mod

		objs = self.OBJECTS if objects is None else objects
		body = {k: d for k, _s, d in objs}
		self.downloads = []

		def download(_c, _b, key, _max):
			self.downloads.append(key)
			return body[key]

		def get_client(_credential=None):
			if error:
				raise error
			return "client"

		page = {"objects": [{"key": k, "size": s} for k, s, _d in objs], "next_token": None}
		return (
			patch.object(s3mod, "get_s3_client", side_effect=get_client),
			patch.object(s3mod, "list_objects_page", return_value=page),
			patch.object(s3mod, "download_object", side_effect=download),
		)

	def _import(self, **kw):
		patches = self._fake_s3(**kw)
		for p in patches:
			p.start()
			self.addCleanup(p.stop)
		return bulk_sources_api.start_import(self.name, "S3", {"bucket": "bk"})

	def test_import_rows_reasons_and_search(self):
		res = self._import()
		self.assertEqual(res["status"], "Scanning")
		rows = self.inputs()
		by = {k.removeprefix("s3://bk/"): (r.status, r.skip_reason) for k, r in rows.items()}
		self.assertEqual(
			by,
			{
				"a.txt": ("Indexed", None),
				"docs/b.md": ("Indexed", None),
				"c.exe": ("Skipped", "Unsupported"),
				"huge.txt": ("Skipped", "Too Large"),
				"zero.txt": ("Skipped", "No Text"),
				"bad.pdf": ("Skipped", "Damaged"),
			},
		)
		self.assertNotIn("huge.txt", self.downloads)
		self.assertNotIn("c.exe", self.downloads)
		head = self.ingestion(res["ingestion"])
		self.assertIn(head.status, ("Completed", "Completed with Errors"))
		self.assertEqual(head.total_items, len(self.OBJECTS))
		self.assertEqual(frappe.db.get_value("Knowledge Source", self.name, "status"), "Ready")

	def test_reimport_is_deduped_by_external_key(self):
		self._import()
		first = {k: r.name for k, r in self.inputs().items()}
		self._import()
		second = self.inputs()
		self.assertEqual({k: r.name for k, r in second.items()}, first)  # same rows, none duplicated
		unchanged = {k: r for k, r in second.items() if r.skip_reason == "Unchanged"}
		self.assertEqual(set(unchanged), {"s3://bk/a.txt", "s3://bk/docs/b.md"})  # same checksum: not re-indexed
		self.assertTrue(all(r.chunks_created == 1 for r in unchanged.values()))  # and the chunks are kept
		self.assertFalse([r for r in second.values() if r.status == "Error"])

	def test_wrong_secret_fails_with_a_plain_reason(self):
		from botocore.exceptions import ClientError

		err = ClientError({"Error": {"Code": "InvalidAccessKeyId", "Message": "AKIAHOSTILE bad"}}, "ListObjectsV2")
		res = self._import(error=err)
		head = self.ingestion(res["ingestion"])
		self.assertEqual(head.status, "Failed")
		self.assertEqual(head.error_message, "The access key or secret was rejected.")
		self.assertNotIn("AKIA", head.error_message)

	def test_private_host_refused_then_allowed_by_site_config(self):
		def guard(_credential=None):
			from huf.ai.knowledge.library.host_guard import ensure_host_allowed

			ensure_host_allowed("http://127.0.0.1:9000")
			return "client"

		import huf.ai.tools.s3 as s3mod

		with patch.object(s3mod, "get_s3_client", side_effect=guard), patch.object(
			s3mod, "list_objects_page", return_value={"objects": [], "next_token": None}
		):
			res = bulk_sources_api.start_import(self.name, "S3", {"bucket": "bk"})
		head = self.ingestion(res["ingestion"])
		self.assertEqual(head.status, "Failed")
		self.assertEqual(head.error_message, connection.BLOCKED)
		with patch.object(connection, "_allowed_hosts", return_value={"127.0.0.1"}):
			with patch.object(s3mod, "get_s3_client", side_effect=guard), patch.object(
				s3mod, "list_objects_page", return_value={"objects": [], "next_token": None}
			):
				res = bulk_sources_api.start_import(self.name, "S3", {"bucket": "bk"})
		head = self.ingestion(res["ingestion"])
		self.assertEqual(head.error_message, "No files found at the source")  # got past the guard

	def test_empty_prefix_is_a_clear_outcome(self):
		res = self._import(objects=[])
		head = self.ingestion(res["ingestion"])
		self.assertEqual(head.status, "Failed")
		self.assertEqual(head.error_message, "No files found at the source")

	def test_delete_source_removes_inputs(self):
		self._import()
		self.assertTrue(self.inputs())
		frappe.delete_doc("Knowledge Source", self.name, ignore_permissions=True, force=True)
		frappe.db.commit()
		self.assertFalse(frappe.db.exists("Knowledge Input", {"knowledge_source": self.name}))


class TestSftpImport(_Base):
	def setUp(self):
		super().setUp()
		self.conn = f"sftp-det-{frappe.generate_hash(length=6)}"
		frappe.get_doc(
			{"doctype": "SSH Connection", "display_name": self.conn, "enabled": 1, "host": "sftp.example.invalid",
			 "port": 22, "username": "u", "auth_method": "Password", "password": "t2-not-a-secret"}
		).insert(ignore_permissions=True, ignore_mandatory=True)
		frappe.db.commit()
		self.conn_name = frappe.db.get_value("SSH Connection", {"display_name": self.conn}, "name")
		self.addCleanup(lambda: (frappe.db.delete("SSH Connection", {"name": self.conn_name}), frappe.db.commit()))

	def _start(self, tree, root="/data"):
		fake = fx.FakeSFTP(tree)
		with patch.object(sftp_client, "open_sftp", return_value=(MagicMock(), fake)):
			return bulk_sources_api.start_import(self.name, "SFTP", {"ssh_connection": self.conn_name, "root_path": root})

	def test_tree_import(self):
		res = self._start({"/data": "dir", "/data/a.txt": b"zebra alpha", "/data/n": "dir", "/data/n/b.md": b"# beta",
			"/data/x.bin": b"zz", "/data/l": "link"})
		by = {k.split("/data/", 1)[1]: (r.status, r.skip_reason) for k, r in self.inputs().items()}
		self.assertEqual(by, {"a.txt": ("Indexed", None), "n/b.md": ("Indexed", None), "x.bin": ("Skipped", "Unsupported")})
		self.assertIn(self.ingestion(res["ingestion"]).status, ("Completed", "Completed with Errors"))

	def test_root_with_dotdot_is_refused_at_validation(self):
		with self.assertRaises(frappe.ValidationError):
			bulk_sources_api.start_import(self.name, "SFTP", {"ssh_connection": self.conn_name, "root_path": "/a/../etc"})

	def test_unreadable_connection_is_refused(self):
		with patch("frappe.has_permission", side_effect=lambda dt, *a, **k: dt != "SSH Connection"):
			with self.assertRaises(frappe.PermissionError):
				bulk_sources_api.start_import(self.name, "SFTP", {"ssh_connection": self.conn_name, "root_path": "/data"})

	def test_guest_cannot_import(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			bulk_sources_api.start_import(self.name, "S3", {"bucket": "bk"})

	def test_login_failure_is_masked(self):
		import paramiko

		with patch.object(sftp_client, "open_sftp", side_effect=paramiko.AuthenticationException("bad pw for u@sftp.example.invalid")):
			res = bulk_sources_api.start_import(self.name, "SFTP", {"ssh_connection": self.conn_name, "root_path": "/data"})
		head = self.ingestion(res["ingestion"])
		self.assertEqual(head.status, "Failed")
		self.assertEqual(head.error_message, "The storage server rejected the login.")


class TestBackendFailureOnTextInput(_Base):
	"""LIVE13 C2: a backend setup error on a Text input must not read as a file-type problem."""

	def _run(self, message):
		from huf.ai.knowledge import indexer

		doc = frappe.get_doc(
			{"doctype": "Knowledge Input", "knowledge_source": self.name, "input_type": "Text", "title": "t", "text": "zebra alpha"}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		backend = MagicMock()
		backend.add_chunks.side_effect = RuntimeError(message)
		with patch.object(indexer, "get_backend", return_value=lambda: backend):
			indexer.process_knowledge_input(doc.name)
		return frappe.db.get_value("Knowledge Input", doc.name, ["status", "error_message"], as_dict=True)

	def test_couchbase_setup_error_is_masked_not_file_type(self):
		row = self._run("Couchbase connection failed: create index failed for host 10.0.0.5:11210 (user admin)")
		self.assertEqual(row.status, "Error")
		self.assertEqual(row.error_message, BACKEND_SETUP_FAILED)
		self.assertNotEqual(row.error_message, FILE_TYPE)
		source_error = frappe.db.get_value("Knowledge Source", self.name, "error_message")
		self.assertEqual(source_error, BACKEND_SETUP_FAILED)

	def test_raw_unknown_backend_error_is_generic_never_raw(self):
		row = self._run("KeyError: {'host': '10.0.0.5'} at /srv/app/x.py line 3")
		self.assertEqual(row.status, "Error")
		self.assertNotIn("10.0.0.5", row.error_message)
		self.assertNotIn("/srv", row.error_message)


if __name__ == "__main__":
	unittest.main()
