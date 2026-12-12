"""T0: scan_failure_reason / storage_reason matrix and run_scan failure path. No network, no DB (mocked frappe)."""

import socket
import unittest
from unittest.mock import MagicMock, patch

import frappe
import paramiko
from botocore.exceptions import (
	ClientError,
	ConnectTimeoutError,
	EndpointConnectionError,
	ReadTimeoutError,
)

from huf.ai.knowledge.library import external_errors as ee
from huf.ai.knowledge.sources import scanners

SENTENCES = {ee.STORAGE_BUCKET, ee.STORAGE_KEY, ee.STORAGE_UNREACHABLE, ee.STORAGE_LOGIN, ee.STORAGE_OTHER}
SECRETS = ("secret-bucket", "10.9.8.7", "private/key.pdf", "AKIAHOSTILE", "/home/deploy", "storage.internal.example")


def _client_error(code, status=400):
	return ClientError(
		{"Error": {"Code": code, "Message": "bucket secret-bucket key private/key.pdf AKIAHOSTILE"},
		 "ResponseMetadata": {"HTTPStatusCode": status}},
		"ListObjectsV2",
	)


MATRIX = [
	(_client_error("NoSuchBucket", 404), ee.STORAGE_BUCKET),
	(_client_error("NoSuchKey", 404), ee.STORAGE_OTHER),
	(_client_error("InvalidAccessKeyId", 403), ee.STORAGE_KEY),
	(_client_error("SignatureDoesNotMatch", 403), ee.STORAGE_KEY),
	(_client_error("AccessDenied", 403), ee.STORAGE_KEY),
	(_client_error("ExpiredToken", 400), ee.STORAGE_KEY),
	(_client_error("SlowDown", 503), ee.STORAGE_OTHER),
	(_client_error("InternalError", 500), ee.STORAGE_OTHER),
	(EndpointConnectionError(endpoint_url="http://10.9.8.7:9000/secret-bucket"), ee.STORAGE_UNREACHABLE),
	(ConnectTimeoutError(endpoint_url="http://10.9.8.7:9000"), ee.STORAGE_UNREACHABLE),
	(ReadTimeoutError(endpoint_url="http://10.9.8.7:9000"), ee.STORAGE_UNREACHABLE),
	(paramiko.AuthenticationException("bad password for deploy@storage.internal.example"), ee.STORAGE_LOGIN),
	(paramiko.ssh_exception.NoValidConnectionsError({("10.9.8.7", 22): OSError("refused")}), ee.STORAGE_UNREACHABLE),
	(socket.gaierror(-2, "Name or service not known storage.internal.example"), ee.STORAGE_UNREACHABLE),
	(ConnectionRefusedError("10.9.8.7:22"), ee.STORAGE_UNREACHABLE),
	(TimeoutError("10.9.8.7"), ee.STORAGE_UNREACHABLE),
	# Not recognised as a storage problem: the generic sentence, never the raw text.
	(paramiko.SSHException("Error reading SSH protocol banner from 10.9.8.7"), None),
	(paramiko.BadHostKeyException("storage.internal.example", MagicMock(), MagicMock()), None),
	(ValueError("root_path must be a path without '..' /home/deploy"), None),
	(KeyError("private/key.pdf"), None),
]


class TestStorageReasonMatrix(unittest.TestCase):
	def test_storage_reason_matrix(self):
		for exc, want in MATRIX:
			with self.subTest(exc=type(exc).__name__, want=want):
				got = ee.storage_reason(exc)
				if want is None and got is not None:  # an OSError subclass may be recognised; still a sentence
					self.assertIn(got, SENTENCES)
				else:
					self.assertEqual(got, want)

	def test_scan_failure_reason_is_always_a_known_sentence_and_masks(self):
		for exc, _want in MATRIX:
			with self.subTest(exc=type(exc).__name__):
				out = scanners.scan_failure_reason(exc)
				self.assertIn(out, SENTENCES)
				for secret in SECRETS:
					self.assertNotIn(secret, out)

	def test_scan_failure_reason_unrecognised_is_storage_other(self):
		self.assertEqual(scanners.scan_failure_reason(ValueError("root_path must be a path without '..'")), ee.STORAGE_OTHER)


class TestValidationErrorPassthrough(unittest.TestCase):
	def _reason(self, message):
		with patch.object(frappe, "clear_messages"):
			return scanners.scan_failure_reason(frappe.ValidationError(message))

	def test_html_stripped(self):
		self.assertEqual(self._reason("<b>That host</b> is <i>not allowed</i>"), "That host is not allowed")

	def test_truncated_to_300(self):
		self.assertEqual(len(self._reason("x" * 1000)), 300)

	def test_empty_falls_back(self):
		self.assertEqual(self._reason(""), ee.STORAGE_OTHER)
		self.assertEqual(self._reason("<p></p>"), ee.STORAGE_OTHER)

	def test_clears_queued_messages(self):
		with patch.object(frappe, "clear_messages") as clear:
			scanners.scan_failure_reason(frappe.ValidationError("x"))
		clear.assert_called_once()


class TestRunScanFailure(unittest.TestCase):
	def _run(self, scanner):
		db = MagicMock()
		db.get_value.return_value = "KS-1"
		with patch.object(frappe, "db", db, create=True), patch.object(frappe, "flags", MagicMock()), patch.object(
			frappe, "conf", {}
		), patch.object(frappe, "get_all", return_value=[]), patch.object(
			frappe, "log_error"
		) as log_error, patch.object(frappe, "clear_messages"), patch.object(frappe, "get_traceback", return_value="tb"), patch.object(
			scanners, "now_datetime", return_value="2026-01-01"
		), patch.object(frappe, "delete_doc") as delete_doc, patch.object(
			scanners, "ScanContext"
		) as ctx_cls, patch.dict(scanners.SCANNERS, {"S3": scanner}):
			ctx = ctx_cls.return_value
			ctx.created_files = ["F1", "F2"]
			ctx.cleanup_created_files.side_effect = lambda: [delete_doc("File", n) for n in ctx.created_files]
			result = scanners.run_scan("ING-1", "S3", {"bucket": "b"})
		return result, db, log_error, delete_doc

	def test_failed_scan_stores_plain_reason_and_cleans_files(self):
		def boom(_ctx, _config):
			raise _client_error("InvalidAccessKeyId", 403)

		result, db, log_error, delete_doc = self._run(boom)
		self.assertEqual(result, {"status": "failed", "error": ee.STORAGE_KEY})
		update = [c for c in db.sql.call_args_list if "status = 'Failed'" in c.args[0]]
		self.assertEqual(len(update), 1)
		stored = update[0].args[1][1]
		self.assertEqual(stored, ee.STORAGE_KEY)
		self.assertNotIn("AKIAHOSTILE", stored)
		self.assertEqual({c.args[1] for c in delete_doc.call_args_list}, {"F1", "F2"})
		db.rollback.assert_called()
		log_error.assert_called_once()  # the raw detail goes to the error log only

	def test_cancelled_scan_cleans_up_and_does_not_fail_the_header(self):
		def cancelled(_ctx, _config):
			raise scanners.ScanCancelled("ING-1")

		result, db, _log, delete_doc = self._run(cancelled)
		self.assertEqual(result, {"status": "cancelled"})
		self.assertFalse([c for c in db.sql.call_args_list if "'Failed'" in c.args[0]])
		self.assertEqual(delete_doc.call_count, 2)


if __name__ == "__main__":
	unittest.main()
