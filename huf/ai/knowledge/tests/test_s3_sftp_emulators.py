"""T2: S3 and SFTP scanners against docker emulators (rustfs, atmoz/sftp). No LLM, no embeddings, no site.

Skipped unless the emulator env vars are set. Start the emulators with rts docker and export:
    HUF_T2_S3_ENDPOINT=http://127.0.0.1:PORT  HUF_T2_S3_ACCESS=...  HUF_T2_S3_SECRET=...
    HUF_T2_SFTP_HOST=127.0.0.1 HUF_T2_SFTP_PORT=PORT HUF_T2_SFTP_USER=rts HUF_T2_SFTP_PASS=rts-test-only
(the atmoz account sees /upload). Replaces the deterministic half of LIVE12; the agent answer stays T3.
Registry: knowledge.remote_backends.
"""

import os
import unittest
import uuid
from unittest.mock import patch

from huf.ai.knowledge.library import external_errors as ee
from huf.ai.knowledge.sources import sftp_client
from huf.ai.knowledge.tests import storage_fakes as fx

E = os.environ
S3_ENV = ("HUF_T2_S3_ENDPOINT", "HUF_T2_S3_ACCESS", "HUF_T2_S3_SECRET")
SFTP_ENV = ("HUF_T2_SFTP_HOST", "HUF_T2_SFTP_PORT", "HUF_T2_SFTP_USER", "HUF_T2_SFTP_PASS")
MAX = 1000
PAGING_KEYS = 1001  # one past the 1000-key page size: forces a second ListObjectsV2 page


def _s3_client(secret=None, endpoint=None):
	import boto3
	from botocore.config import Config

	return boto3.client(
		"s3", endpoint_url=endpoint or E["HUF_T2_S3_ENDPOINT"], region_name="us-east-1",
		aws_access_key_id=E["HUF_T2_S3_ACCESS"], aws_secret_access_key=secret or E["HUF_T2_S3_SECRET"],
		config=Config(retries={"max_attempts": 1}, connect_timeout=3, read_timeout=5, s3={"addressing_style": "path"}),
	)


@unittest.skipUnless(all(E.get(k) for k in S3_ENV), "S3 emulator env vars not set (T2)")
class TestS3Emulator(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.bucket = f"t2-{uuid.uuid4().hex[:10]}"
		cls.client = _s3_client()
		cls.client.create_bucket(Bucket=cls.bucket)
		put = lambda k, d: cls.client.put_object(Bucket=cls.bucket, Key=k, Body=d)  # noqa: E731
		put("docs/a.txt", b"zebra alpha")
		put("docs/nested/b.md", b"# giraffe")
		put("docs/zero.txt", b"")
		put("docs/bad.pdf", b"not a pdf")
		put("docs/blob.bin", b"\x00\x01")
		put("docs/big.txt", b"x" * (MAX + 1))
		put("other/c.txt", b"other prefix")
		for i in range(PAGING_KEYS):
			put(f"many/{i:04d}.txt", b"x")

	@classmethod
	def tearDownClass(cls):
		try:
			for page in cls.client.get_paginator("list_objects_v2").paginate(Bucket=cls.bucket):
				for o in page.get("Contents", []):
					cls.client.delete_object(Bucket=cls.bucket, Key=o["Key"])
			cls.client.delete_bucket(Bucket=cls.bucket)
		except Exception:  # noqa: BLE001 -- emulator cleanup only
			pass

	def _scan(self, bucket=None, prefix="", client=None, max_files=2000):
		import huf.ai.tools.s3 as s3mod

		scanners, ctx = fx.make_ctx(max_files=max_files, max_file_bytes=MAX)
		with patch.object(s3mod, "get_s3_client", return_value=client or self.client), patch.object(
			scanners, "make_private_file", side_effect=fx.fake_file_factory()
		):
			scanners.scan_s3(ctx, {"bucket": bucket or self.bucket, "prefix": prefix})
		return ctx

	def test_prefix_counts_and_reasons(self):
		ctx = self._scan(prefix="docs/")
		got = {e["external_key"].split("/", 3)[3]: e.get("skip_reason") for e in ctx.entries}
		self.assertEqual(
			got,
			{
				"docs/a.txt": None,
				"docs/bad.pdf": "Damaged",
				"docs/big.txt": "Too Large",
				"docs/blob.bin": "Unsupported",
				"docs/nested/b.md": None,
				"docs/zero.txt": "No Text",
			},
		)
		self.assertNotIn("other/c.txt", " ".join(e["external_key"] for e in ctx.entries))

	def test_paging_past_1000_keys(self):
		ctx = self._scan(prefix="many/")
		self.assertEqual(len(ctx.entries), PAGING_KEYS)
		self.assertFalse(ctx.truncated)
		keys = [e["external_key"] for e in ctx.entries]
		self.assertEqual(keys, sorted(keys))  # S3 lists in key order

	def test_empty_prefix_is_a_clear_empty_outcome(self):
		self.assertEqual(self._scan(prefix="nothing-here/").entries, [])

	def test_wrong_secret_gives_the_key_sentence(self):
		with self.assertRaises(Exception) as cm:
			self._scan(client=_s3_client(secret="wrong-secret-value"))
		self.assertEqual(ee.storage_reason(cm.exception), ee.STORAGE_KEY)

	def test_missing_bucket_gives_the_bucket_sentence(self):
		with self.assertRaises(Exception) as cm:
			self._scan(bucket="t2-does-not-exist-" + uuid.uuid4().hex[:6])
		self.assertEqual(ee.storage_reason(cm.exception), ee.STORAGE_BUCKET)

	def test_closed_port_gives_the_unreachable_sentence(self):
		with self.assertRaises(Exception) as cm:
			self._scan(client=_s3_client(endpoint="http://127.0.0.1:9"))
		self.assertEqual(ee.storage_reason(cm.exception), ee.STORAGE_UNREACHABLE)
		self.assertNotIn("127.0.0.1", ee.storage_reason(cm.exception))

	def test_allowlist_toggles_at_runtime(self):
		from huf.ai.knowledge.api import connection

		with patch.object(connection, "_allowed_hosts", return_value=set()):
			self.assertFalse(connection.host_allowed("http://127.0.0.1:9000"))
		with patch.object(connection, "_allowed_hosts", return_value={"127.0.0.1"}):
			self.assertTrue(connection.host_allowed("http://127.0.0.1:9000"))


@unittest.skipUnless(all(E.get(k) for k in SFTP_ENV), "SFTP emulator env vars not set (T2)")
class TestSftpEmulator(unittest.TestCase):
	ROOT = "/upload/t2-" + uuid.uuid4().hex[:8]

	def _open(self, password=None, port=None):
		import paramiko

		t = paramiko.Transport((E["HUF_T2_SFTP_HOST"], int(port or E["HUF_T2_SFTP_PORT"])))
		t.banner_timeout = 5
		t.connect(username=E["HUF_T2_SFTP_USER"], password=password or E["HUF_T2_SFTP_PASS"])
		return t, paramiko.SFTPClient.from_transport(t)

	@classmethod
	def setUpClass(cls):
		self = cls()
		t, sftp = self._open()
		try:
			for d in (cls.ROOT, cls.ROOT + "/n"):
				sftp.mkdir(d)
			for path, data in {
				"/a.txt": b"zebra alpha", "/n/b.md": b"# giraffe", "/zero.txt": b"", "/blob.bin": b"zz",
				"/big.txt": b"x" * (MAX + 1), "/bad.pdf": b"nope",
			}.items():
				with sftp.open(cls.ROOT + path, "wb") as fh:
					fh.write(data)
		finally:
			t.close()

	@classmethod
	def tearDownClass(cls):
		self = cls()
		t, sftp = self._open()
		try:
			for p in ("/a.txt", "/n/b.md", "/zero.txt", "/blob.bin", "/big.txt", "/bad.pdf"):
				sftp.remove(cls.ROOT + p)
			sftp.rmdir(cls.ROOT + "/n")
			sftp.rmdir(cls.ROOT)
		except Exception:  # noqa: BLE001
			pass
		t.close()

	def _scan(self, root=None, password=None, port=None):
		scanners, ctx = fx.make_ctx(max_file_bytes=MAX)
		pair = self._open(password=password, port=port)
		with patch.object(sftp_client, "open_sftp", return_value=pair), patch.object(
			scanners, "make_private_file", side_effect=fx.fake_file_factory()
		):
			scanners.scan_sftp(ctx, {"ssh_connection": "conn-1", "root_path": root or self.ROOT})
		return ctx

	def test_tree_counts_and_reasons(self):
		ctx = self._scan()
		got = {e["external_key"].split(self.ROOT + "/")[1]: e.get("skip_reason") for e in ctx.entries}
		self.assertEqual(
			got,
			{"a.txt": None, "bad.pdf": "Damaged", "big.txt": "Too Large", "blob.bin": "Unsupported",
			 "n/b.md": None, "zero.txt": "No Text"},
		)

	def test_missing_root_is_an_empty_outcome(self):
		self.assertEqual(self._scan(root="/upload/does-not-exist").entries, [])

	def test_wrong_password_gives_the_login_sentence(self):
		import paramiko

		with self.assertRaises(paramiko.AuthenticationException) as cm:
			self._open(password="wrong-password")
		self.assertEqual(ee.storage_reason(cm.exception), ee.STORAGE_LOGIN)

	def test_closed_port_gives_the_unreachable_sentence(self):
		import socket

		# open_sftp dials with socket.create_connection (ssh_transport._connect_transport), not paramiko's own dialer.
		with self.assertRaises(OSError) as cm:
			socket.create_connection((E["HUF_T2_SFTP_HOST"], 9), timeout=3)
		self.assertEqual(ee.storage_reason(cm.exception), ee.STORAGE_UNREACHABLE)

	def test_root_with_dotdot_refused(self):
		scanners, ctx = fx.make_ctx()
		with self.assertRaises(ValueError):
			scanners.scan_sftp(ctx, {"ssh_connection": "c", "root_path": "/upload/../etc"})


if __name__ == "__main__":
	unittest.main()
