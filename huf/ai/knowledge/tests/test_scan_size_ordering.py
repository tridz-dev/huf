"""T0: size/extension ordering at the classify and scanner level (S3, SFTP). No network, no DB.

Registry: knowledge.remote_backends. Known product gap (a size that lies low aborts the whole scan) is pinned
as an expectedFailure; see BUG-1 in the lane report.
"""

import unittest
from unittest.mock import MagicMock, patch

from botocore.stub import Stubber

from huf.ai.knowledge.library.external_errors import STORAGE_OTHER
from huf.ai.knowledge.sources import sftp_client
from huf.ai.knowledge.sources.safety import IMAGE_EXTENSIONS, Limits, classify, limits_for_stages
from huf.ai.knowledge.tests import storage_fakes as fx

MAX = 1000


class TestClassifyOrdering(unittest.TestCase):
	def setUp(self):
		self.lim = Limits(max_file_bytes=MAX, max_files=10)

	def test_unsupported_beats_too_large_for_any_size(self):
		for size in (0, 1, MAX, MAX + 1, 10**12):
			self.assertEqual(classify("a.exe", size, self.lim), "Unsupported", size)

	def test_boundaries(self):
		self.assertIsNone(classify("a.txt", MAX, self.lim))
		self.assertEqual(classify("a.txt", MAX + 1, self.lim), "Too Large")

	def test_odd_sizes_are_accepted(self):
		for size in (None, 0, -5):
			self.assertIsNone(classify("a.txt", size, self.lim), size)

	def test_case_and_double_extensions_and_dotfiles(self):
		self.assertIsNone(classify("REPORT.PDF", 1, self.lim))
		self.assertIsNone(classify("a.tar.txt", 1, self.lim))
		self.assertEqual(classify("a.txt.exe", 1, self.lim), "Unsupported")
		self.assertEqual(classify(".txt", 1, self.lim), "Unsupported")  # dotfile: no extension
		self.assertEqual(classify(".gitignore", 1, self.lim), "Unsupported")
		self.assertEqual(classify("noext", 1, self.lim), "Unsupported")
		self.assertEqual(classify("dir/", 1, self.lim), "Unsupported")

	def test_images_only_with_ocr_or_vision_stage(self):
		self.assertEqual(classify("a.png", 1, self.lim), "Unsupported")
		for stages in (["extract_ocr"], ["extract_vision"], ["chunk", "extract_ocr"]):
			wide = limits_for_stages(self.lim, stages)
			for ext in IMAGE_EXTENSIONS:
				self.assertIsNone(classify("x" + ext, 1, wide), (stages, ext))
		self.assertIs(limits_for_stages(self.lim, ["chunk"]), self.lim)
		self.assertIs(limits_for_stages(self.lim, None), self.lim)


def _scan_s3(objects, downloads, *, max_files=1000, config=None):
	"""Run scan_s3 against a Stubber client. objects: [(key, listed_size)], downloads: {key: bytes}."""
	scanners, ctx = fx.make_ctx(max_files=max_files, max_file_bytes=MAX)
	client = fx.stub_client()
	import huf.ai.tools.s3 as s3mod

	spy = MagicMock(wraps=s3mod.download_object)

	with Stubber(client) as stub:
		fx.add_list_page(stub, "bk", "", [fx.obj(k, s) for k, s in objects])
		for key, data in downloads.items():
			fx.add_get(stub, "bk", key, data)
		with patch.object(s3mod, "get_s3_client", return_value=client), patch.object(
			s3mod, "download_object", spy
		), patch.object(scanners, "make_private_file", side_effect=fx.fake_file_factory()):
			error = None
			try:
				scanners.scan_s3(ctx, config or {"bucket": "bk"})
			except Exception as exc:  # noqa: BLE001
				error = exc
	return ctx, spy, error


class TestS3ScannerOrdering(unittest.TestCase):
	def test_over_limit_and_unsupported_are_never_downloaded(self):
		ctx, spy, err = _scan_s3(
			[("big.txt", MAX + 1), ("a.exe", 5), ("ok.txt", 3)], {"ok.txt": b"abc"}
		)
		self.assertIsNone(err)
		self.assertEqual([c.args[2] for c in spy.call_args_list], ["ok.txt"])
		reasons = {e["external_key"]: e.get("skip_reason") for e in ctx.entries}
		self.assertEqual(reasons["s3://bk/big.txt"], "Too Large")
		self.assertEqual(reasons["s3://bk/a.exe"], "Unsupported")
		self.assertIsNone(reasons["s3://bk/ok.txt"])

	def test_zero_byte_object_is_no_text(self):
		ctx, _spy, err = _scan_s3([("z.txt", 0)], {"z.txt": b""})
		self.assertIsNone(err)
		self.assertEqual(ctx.entries[0]["skip_reason"], "No Text")
		self.assertIsNone(ctx.entries[0]["file"])

	def test_directory_like_keys_are_skipped_by_the_listing(self):
		scanners, ctx = fx.make_ctx(max_file_bytes=MAX)
		client = fx.stub_client()
		import huf.ai.tools.s3 as s3mod

		with Stubber(client) as stub:
			fx.add_list_page(stub, "bk", "", [fx.obj("d/", 0), fx.obj("d/e/", 0)])
			with patch.object(s3mod, "get_s3_client", return_value=client):
				scanners.scan_s3(ctx, {"bucket": "bk"})
		self.assertEqual(ctx.entries, [])

	def test_truncation_sets_flag_and_stops_paging(self):
		scanners, ctx = fx.make_ctx(max_files=2, max_file_bytes=MAX)
		client = fx.stub_client()
		import huf.ai.tools.s3 as s3mod

		with Stubber(client) as stub:
			fx.add_list_page(stub, "bk", "", [fx.obj(f"{i}.txt", 1) for i in range(3)], next_token="more")
			for i in range(2):
				fx.add_get(stub, "bk", f"{i}.txt", b"x")
			# no second page registered: fetching it would raise from the Stubber
			with patch.object(s3mod, "get_s3_client", return_value=client), patch.object(
				scanners, "make_private_file", side_effect=fx.fake_file_factory()
			):
				scanners.scan_s3(ctx, {"bucket": "bk"})
			stub.assert_no_pending_responses()
		self.assertTrue(ctx.truncated)
		self.assertEqual(len(ctx.entries), 2)

	def test_unicode_and_very_long_keys_are_deterministic(self):
		long_key = "é/" + "ü" * 300 + ".txt"
		ctx1, _s, e1 = _scan_s3([(long_key, 1), ("日本語.txt", 1)], {long_key: b"a", "日本語.txt": b"b"})
		ctx2, _s, e2 = _scan_s3([(long_key, 1), ("日本語.txt", 1)], {long_key: b"a", "日本語.txt": b"b"})
		self.assertIsNone(e1 or e2)
		keys1 = [e["external_key"] for e in ctx1.entries]
		self.assertEqual(keys1, [e["external_key"] for e in ctx2.entries])
		self.assertTrue(all(len(k) <= 255 for k in keys1))
		self.assertEqual(keys1[1], "s3://bk/日本語.txt")
		self.assertEqual(keys1[0][190], "#")

	def test_lying_size_aborts_scan_with_a_masked_reason(self):
		# Listing says 5 bytes, the object is bigger: download_object raises ValueError.
		from huf.ai.knowledge.sources.scanners import scan_failure_reason

		ctx, _spy, err = _scan_s3([("a.txt", 5)], {"a.txt": b"x" * (MAX + 5)})
		self.assertIsInstance(err, ValueError)
		reason = scan_failure_reason(err)
		self.assertEqual(reason, STORAGE_OTHER)
		self.assertNotIn("a.txt", reason)

	@unittest.expectedFailure  # BUG-1: one lying object fails the whole S3 import; it should be a per-item Too Large skip
	def test_lying_size_is_a_per_item_skip(self):
		ctx, _spy, err = _scan_s3(
			[("a.txt", 5), ("b.txt", 1)], {"a.txt": b"x" * (MAX + 5), "b.txt": b"y"}
		)
		self.assertIsNone(err)
		by_key = {e["external_key"]: e for e in ctx.entries}
		self.assertEqual(by_key["s3://bk/a.txt"]["skip_reason"], "Too Large")
		self.assertTrue(by_key["s3://bk/b.txt"]["file"])


def _scan_sftp(tree, *, max_files=1000, lie=None, root="/data"):
	scanners, ctx = fx.make_ctx(max_files=max_files, max_file_bytes=MAX)
	fake = fx.FakeSFTP(tree, lie_about_size=lie)
	transport = MagicMock()
	with patch.object(sftp_client, "open_sftp", return_value=(transport, fake)), patch.object(
		scanners, "make_private_file", side_effect=fx.fake_file_factory()
	):
		error = None
		try:
			scanners.scan_sftp(ctx, {"ssh_connection": "conn-1", "root_path": root})
		except Exception as exc:  # noqa: BLE001
			error = exc
	return ctx, fake, transport, error


class TestSftpScannerOrdering(unittest.TestCase):
	def test_listing_size_over_limit_is_skipped_without_open(self):
		tree = {"/data": "dir", "/data/big.txt": b"x" * (MAX + 1), "/data/a.exe": b"x", "/data/ok.txt": b"hi"}
		ctx, fake, transport, err = _scan_sftp(tree)
		self.assertIsNone(err)
		self.assertEqual(fake.opened, ["/data/ok.txt"])
		by_key = {e["external_key"]: e.get("skip_reason") for e in ctx.entries}
		self.assertEqual(by_key["sftp://conn-1/data/big.txt"], "Too Large")
		self.assertEqual(by_key["sftp://conn-1/data/a.exe"], "Unsupported")
		transport.close.assert_called_once()

	def test_read_remote_over_limit_raises_and_is_masked(self):
		from huf.ai.knowledge.sources.scanners import scan_failure_reason

		fake = fx.FakeSFTP({"/f.txt": b"x" * 50})
		with self.assertRaises(ValueError) as cm:
			sftp_client.read_remote(fake, "/f.txt", 10)
		self.assertEqual(scan_failure_reason(cm.exception), STORAGE_OTHER)
		self.assertEqual(sftp_client.read_remote(fake, "/f.txt", 50), b"x" * 50)  # exactly the limit is fine

	def test_lying_listing_aborts_but_closes_transport(self):
		tree = {"/data": "dir", "/data/a.txt": b"x" * (MAX + 9)}
		_ctx, _fake, transport, err = _scan_sftp(tree, lie={"/data/a.txt": 3})
		self.assertIsInstance(err, ValueError)  # same gap as BUG-1 for SFTP
		transport.close.assert_called_once()

	def test_max_files_truncation_breaks(self):
		tree = {"/data": "dir", **{f"/data/{i:02d}.txt": b"x" for i in range(6)}}
		ctx, fake, _t, err = _scan_sftp(tree, max_files=3)
		self.assertIsNone(err)
		self.assertTrue(ctx.truncated)
		self.assertEqual(len(ctx.entries), 3)
		self.assertEqual(len(fake.opened), 3)

	def test_zero_byte_remote_file_is_no_text(self):
		ctx, _f, _t, err = _scan_sftp({"/data": "dir", "/data/e.txt": b""})
		self.assertIsNone(err)
		self.assertEqual(ctx.entries[0]["skip_reason"], "No Text")

	def test_long_unicode_remote_path_key(self):
		name = "é" * 300 + ".txt"
		ctx, _f, _t, _e = _scan_sftp({"/data": "dir", f"/data/{name}": b"x"})
		key = ctx.entries[0]["external_key"]
		self.assertEqual(len(key), 191 + 40)
		self.assertEqual(key, _scan_sftp({"/data": "dir", f"/data/{name}": b"x"})[0].entries[0]["external_key"])


if __name__ == "__main__":
	unittest.main()
