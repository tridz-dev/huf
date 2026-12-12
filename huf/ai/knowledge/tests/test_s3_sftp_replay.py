"""T0 recorded-fixture replay: canned S3 ListObjectsV2 pages and an in-memory SFTP tree through the real
scanners. No network, no DB, seeded randomness. Registry: knowledge.remote_backends."""

import random
import unittest
from unittest.mock import MagicMock, patch

from botocore.stub import Stubber

from huf.ai.knowledge.sources import sftp_client
from huf.ai.knowledge.tests import storage_fakes as fx

MAX = 1000


def _replay_s3(pages, bodies, *, max_files=2000, prefix=""):
	"""pages: [(contents, next_token)] in order. bodies: {key: bytes}. Stubber is an ordered queue."""
	import huf.ai.tools.s3 as s3mod

	scanners, ctx = fx.make_ctx(max_files=max_files, max_file_bytes=MAX)
	client = fx.stub_client()
	requested = []
	with Stubber(client) as stub:
		token = None
		for contents, nxt in pages:
			fx.add_list_page(stub, "bk", prefix, contents, next_token=nxt, token=token)
			requested.append(token)
			token = nxt
			for item in contents:  # the scanner downloads page by page, before it asks for the next one
				if item["Key"] in bodies:
					fx.add_get(stub, "bk", item["Key"], bodies[item["Key"]])
		with patch.object(s3mod, "get_s3_client", return_value=client), patch.object(
			scanners, "make_private_file", side_effect=fx.fake_file_factory()
		):
			scanners.scan_s3(ctx, {"bucket": "bk", "prefix": prefix})
		stub.assert_no_pending_responses()
	return ctx


class TestS3Replay(unittest.TestCase):
	def test_three_pages_mixed_content(self):
		pages = [
			([fx.obj("docs/"), fx.obj("docs/a.txt", 3), fx.obj("docs/b.pdf", 20)], "t1"),
			([fx.obj("docs/c.md", 2), fx.obj("docs/zero.txt", 0), fx.obj("docs/huge.txt", MAX + 1)], "t2"),
			([fx.obj("docs/sub/"), fx.obj("docs/sub/d.exe", 4), fx.obj("docs/sub/e.txt", 1)], None),
		]
		bodies = {
			"docs/a.txt": b"abc",
			"docs/b.pdf": b"not a pdf at all!!",  # PDF magic missing -> Damaged
			"docs/c.md": b"#c",
			"docs/zero.txt": b"",
			"docs/sub/e.txt": b"e",
		}
		ctx = _replay_s3(pages, bodies, prefix="docs/")
		got = [(e["external_key"], e.get("skip_reason")) for e in ctx.entries]
		self.assertEqual(
			got,
			[
				("s3://bk/docs/a.txt", None),
				("s3://bk/docs/b.pdf", "Damaged"),
				("s3://bk/docs/c.md", None),
				("s3://bk/docs/zero.txt", "No Text"),
				("s3://bk/docs/huge.txt", "Too Large"),
				("s3://bk/docs/sub/d.exe", "Unsupported"),
				("s3://bk/docs/sub/e.txt", None),
			],
		)
		self.assertFalse(ctx.truncated)
		self.assertEqual(sum(1 for e in ctx.entries if e["file"]), 3)
		self.assertTrue(all(len(e["checksum"]) == 64 for e in ctx.entries if e["file"]))

	def test_listing_order_is_preserved_and_repeatable(self):
		rng = random.Random(7)
		keys = [f"k{rng.randrange(10**6):06d}.txt" for _ in range(40)]
		pages = [([fx.obj(k, 1) for k in keys[:20]], "t"), ([fx.obj(k, 1) for k in keys[20:]], None)]
		first = _replay_s3(pages, {k: b"x" for k in keys})
		second = _replay_s3(pages, {k: b"x" for k in keys})
		want = [f"s3://bk/{k}" for k in keys]
		self.assertEqual([e["external_key"] for e in first.entries], want)
		self.assertEqual([e["checksum"] for e in first.entries], [e["checksum"] for e in second.entries])

	def test_paging_past_1000_keys_without_a_server(self):
		keys = [f"bulk/{i:04d}.txt" for i in range(1500)]
		pages = [([fx.obj(k, 1) for k in keys[:1000]], "page2"), ([fx.obj(k, 1) for k in keys[1000:]], None)]
		ctx = _replay_s3(pages, {k: b"x" for k in keys}, prefix="bulk/")
		self.assertEqual(len(ctx.entries), 1500)
		self.assertFalse(ctx.truncated)
		self.assertEqual(ctx.entries[1000]["external_key"], "s3://bk/bulk/1000.txt")

	def test_default_cap_truncates_large_listing(self):
		keys = [f"{i:04d}.txt" for i in range(1500)]
		pages = [([fx.obj(k, 1) for k in keys[:1000]], "p2"), ([fx.obj(k, 1) for k in keys[1000:]], None)]
		import huf.ai.tools.s3 as s3mod

		scanners, ctx = fx.make_ctx(max_files=1000, max_file_bytes=MAX)
		client = fx.stub_client()
		with Stubber(client) as stub:
			fx.add_list_page(stub, "bk", "", pages[0][0], next_token="p2")
			for k in keys[:1000]:
				fx.add_get(stub, "bk", k, b"x")
			# page 2 is listed (the cap is only noticed on the 1001st key), nothing on it is downloaded
			fx.add_list_page(stub, "bk", "", pages[1][0], token="p2")
			with patch.object(s3mod, "get_s3_client", return_value=client), patch.object(
				scanners, "make_private_file", side_effect=fx.fake_file_factory()
			):
				scanners.scan_s3(ctx, {"bucket": "bk"})
			stub.assert_no_pending_responses()
		self.assertEqual(len(ctx.entries), 1000)
		self.assertTrue(ctx.truncated)

	def test_truncated_flag_without_token_terminates(self):
		# IsTruncated true but no continuation token: the loop must stop, not spin.
		import huf.ai.tools.s3 as s3mod

		scanners, ctx = fx.make_ctx(max_file_bytes=MAX)
		client = fx.stub_client()
		with Stubber(client) as stub:
			stub.add_response(
				"list_objects_v2",
				{"IsTruncated": True, "Contents": [fx.obj("a.txt", 1)]},
				{"Bucket": "bk", "Prefix": "", "MaxKeys": 1000},
			)
			fx.add_get(stub, "bk", "a.txt", b"x")
			with patch.object(s3mod, "get_s3_client", return_value=client), patch.object(
				scanners, "make_private_file", side_effect=fx.fake_file_factory()
			):
				scanners.scan_s3(ctx, {"bucket": "bk"})
		self.assertEqual(len(ctx.entries), 1)

	def test_empty_prefix_gives_no_entries(self):
		ctx = _replay_s3([([], None)], {}, prefix="nothing/")
		self.assertEqual(ctx.entries, [])
		self.assertFalse(ctx.truncated)


TREE = {
	"/data": "dir",
	"/data/a.txt": b"alpha",
	"/data/b.md": b"# beta",
	"/data/link.txt": "link",
	"/data/secret": "denied",
	"/data/secret/x.txt": b"hidden",
	"/data/huge.txt": b"h" * (MAX + 1),
	"/data/nested": "dir",
	"/data/nested/deep": "dir",
	"/data/nested/deep/c.txt": b"gamma",
	"/data/nested/d.bin": b"zz",
	"/data/nested/empty.txt": b"",
	"/data/bad.pdf": b"nope",
}


def _replay_sftp(tree=TREE, max_files=1000, root="/data"):
	scanners, ctx = fx.make_ctx(max_files=max_files, max_file_bytes=MAX)
	fake = fx.FakeSFTP(tree)
	transport = MagicMock()
	with patch.object(sftp_client, "open_sftp", return_value=(transport, fake)), patch.object(
		scanners, "make_private_file", side_effect=fx.fake_file_factory()
	):
		scanners.scan_sftp(ctx, {"ssh_connection": "conn-1", "root_path": root})
	return ctx, fake, transport


class TestSftpReplay(unittest.TestCase):
	def test_tree_entries_skip_reasons_and_keys(self):
		ctx, fake, transport = _replay_sftp()
		got = {e["external_key"]: e.get("skip_reason") for e in ctx.entries}
		self.assertEqual(
			got,
			{
				"sftp://conn-1/data/a.txt": None,
				"sftp://conn-1/data/b.md": None,
				"sftp://conn-1/data/bad.pdf": "Damaged",
				"sftp://conn-1/data/huge.txt": "Too Large",
				"sftp://conn-1/data/nested/d.bin": "Unsupported",
				"sftp://conn-1/data/nested/empty.txt": "No Text",
				"sftp://conn-1/data/nested/deep/c.txt": None,
			},
		)
		self.assertNotIn("/data/link.txt", fake.opened)  # symlinks are never followed
		self.assertNotIn("/data/secret/x.txt", fake.opened)  # permission-denied dir is skipped, scan goes on
		self.assertNotIn("/data/huge.txt", fake.opened)
		transport.close.assert_called_once()

	def test_order_is_stable_across_runs(self):
		first = [e["external_key"] for e in _replay_sftp()[0].entries]
		self.assertEqual(first, [e["external_key"] for e in _replay_sftp()[0].entries])
		self.assertEqual(first[:3], [
			"sftp://conn-1/data/a.txt",
			"sftp://conn-1/data/b.md",
			"sftp://conn-1/data/bad.pdf",
		])

	def test_root_normalisation(self):
		ctx, _f, _t = _replay_sftp(root="data/")
		self.assertTrue(ctx.entries[0]["external_key"].startswith("sftp://conn-1/data/"))

	def test_root_with_dotdot_is_refused_before_any_io(self):
		scanners, ctx = fx.make_ctx()
		opener = MagicMock()
		with patch.object(sftp_client, "open_sftp", opener):
			with self.assertRaises(ValueError):
				scanners.scan_sftp(ctx, {"ssh_connection": "conn-1", "root_path": "/data/../etc"})
		opener.assert_not_called()

	def test_missing_root_gives_empty_scan(self):
		ctx, _f, transport = _replay_sftp(tree={"/other": "dir"}, root="/data")
		self.assertEqual(ctx.entries, [])
		transport.close.assert_called_once()

	def test_depth_cap_stops_runaway_trees(self):
		tree = {"/data": "dir"}
		path = "/data"
		for i in range(sftp_client.MAX_WALK_DEPTH + 3):
			path += f"/d{i}"
			tree[path] = "dir"
		tree[path + "/deep.txt"] = b"x"
		tree["/data/d0/top.txt"] = b"x"
		ctx, _f, _t = _replay_sftp(tree=tree)
		keys = [e["external_key"] for e in ctx.entries]
		self.assertEqual(keys, ["sftp://conn-1/data/d0/top.txt"])


if __name__ == "__main__":
	unittest.main()
