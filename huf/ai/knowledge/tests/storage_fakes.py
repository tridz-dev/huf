"""Fixtures for scanner tests: an S3 client driven by botocore Stubber and an in-memory SFTP tree.

No network, no DB. Everything is deterministic (callers seed any randomness).
"""

import datetime
import io
import posixpath
import stat
import types
from unittest.mock import MagicMock

import boto3
from botocore.response import StreamingBody
from botocore.stub import Stubber

from huf.ai.knowledge.sources.safety import Limits

WHEN = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)


def stub_client():
	"""Real botocore S3 client with dummy credentials (never dials out under a Stubber)."""
	return boto3.client(
		"s3", region_name="us-east-1", aws_access_key_id="AKIATEST", aws_secret_access_key="secret",
		endpoint_url="http://127.0.0.1:9",
	)


def obj(key, size=1):
	return {"Key": key, "Size": size, "LastModified": WHEN, "ETag": '"e"'}


def body(data: bytes):
	return StreamingBody(io.BytesIO(data), len(data))


def add_list_page(stub: Stubber, bucket, prefix, contents, next_token=None, token=None, page_size=1000):
	expected = {"Bucket": bucket, "Prefix": prefix, "MaxKeys": page_size}
	if token:
		expected["ContinuationToken"] = token
	resp = {"IsTruncated": bool(next_token), "Contents": contents}
	if next_token:
		resp["NextContinuationToken"] = next_token
	stub.add_response("list_objects_v2", resp, expected)


def add_get(stub: Stubber, bucket, key, data: bytes, declared=True):
	resp = {"Body": body(data)}
	if declared:
		resp["ContentLength"] = len(data)
	stub.add_response("get_object", resp, {"Bucket": bucket, "Key": key})


def make_ctx(max_files=1000, max_file_bytes=1000, extensions=None):
	"""ScanContext with DB heartbeats and File creation replaced by in-memory fakes."""
	from huf.ai.knowledge.sources import scanners

	kwargs = {"max_files": max_files, "max_file_bytes": max_file_bytes}
	if extensions:
		kwargs["extensions"] = extensions
	ctx = scanners.ScanContext("ING-1", "KS-1", Limits(**kwargs))
	ctx.touch = MagicMock()
	ctx._beat = MagicMock()
	ctx._scan_ok = lambda key, content: True  # the ClamAV gate reads site config; covered by test_malware_scan
	return scanners, ctx


def fake_file_factory():
	counter = [0]

	def make(_source, name, _content):
		counter[0] += 1
		return types.SimpleNamespace(name=f"F{counter[0]}", file_url=f"/private/files/{counter[0]}-{name[:20]}")

	return make


class FakeAttr:
	def __init__(self, filename, mode, size=0):
		self.filename, self.st_mode, self.st_size = filename, mode, size


class FakeSFTP:
	"""Tree = {path: bytes | "dir" | "link" | "denied"}; paths absolute POSIX."""

	def __init__(self, tree, lie_about_size=None):
		self.tree = dict(tree)
		self.lie = lie_about_size or {}  # path -> size reported by listdir_attr
		self.opened = []
		self.listed = []

	def listdir_attr(self, path):
		self.listed.append(path)
		if self.tree.get(path) == "denied":
			raise PermissionError(13, "denied")
		out = []
		for p, v in self.tree.items():
			if posixpath.dirname(p) == path and p != path:
				name = posixpath.basename(p)
				if v == "dir" or v == "denied":
					out.append(FakeAttr(name, stat.S_IFDIR | 0o755))
				elif v == "link":
					out.append(FakeAttr(name, stat.S_IFLNK | 0o777))
				else:
					out.append(FakeAttr(name, stat.S_IFREG | 0o644, self.lie.get(p, len(v))))
		return out

	def open(self, path, _mode="rb"):
		self.opened.append(path)
		data = self.tree[path]
		handle = MagicMock()
		handle.__enter__ = lambda s: s
		handle.__exit__ = lambda s, *a: False
		handle.read = lambda n=-1: data if n < 0 else data[:n]
		return handle
