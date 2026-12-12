"""Optional Pinecone host: validation, client wiring, Test connection, SSRF check, key masking."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.api import connection
from huf.ai.knowledge.api.secret_mask import PLACEHOLDER, is_secret_key, mask_config, merge_placeholders
from huf.ai.knowledge.backends import pinecone_backend as pb
from huf.ai.knowledge.backends.pinecone_backend import PineconeBackend
from huf.ai.knowledge.library.pinecone_host import index_host_for, normalize_pinecone_host
from huf.ai.knowledge.tests.test_connection_probe import _call


class FakeIndex:
	def __init__(self):
		self.calls = []

	def upsert(self, **kw):
		self.calls.append("upsert")

	def query(self, **kw):
		self.calls.append("query")
		return {"matches": []}

	def delete(self, **kw):
		self.calls.append("delete")


class FakePinecone:
	"""Records constructor args; mimics the Pinecone Local split between control and index hosts."""

	instances = []  # noqa: RUF012

	def __init__(self, api_key=None, host=None, **kw):
		self.api_key, self.host = api_key, host
		self.index = FakeIndex()
		self.index_kwargs = None
		self.created = []
		FakePinecone.instances.append(self)

	def list_indexes(self):
		return []

	def has_index(self, name):
		return True

	def describe_index(self, name):
		return SimpleNamespace(dimension=1536, host="localhost:5081")

	def Index(self, name="", host="", **kw):
		self.index_kwargs = {"name": name, "host": host}
		return self.index

	def create_index(self, **kw):
		self.created.append(kw)


class TestNormalize(unittest.TestCase):
	def setUp(self):
		self._flags = getattr(frappe.local, "flags", None)
		frappe.local.flags = frappe._dict()
		self._log = getattr(frappe.local, "message_log", None)
		frappe.local.message_log = []

	def tearDown(self):
		frappe.local.flags = self._flags
		frappe.local.message_log = self._log

	def test_unset(self):
		for v in (None, "", "   "):
			self.assertIsNone(normalize_pinecone_host(v))

	def test_accepts(self):
		self.assertEqual(normalize_pinecone_host("http://localhost:5080"), "http://localhost:5080")
		self.assertEqual(normalize_pinecone_host("idx.example.com"), "https://idx.example.com")
		self.assertEqual(normalize_pinecone_host(" https://a.b:443/ "), "https://a.b:443")

	def test_rejects(self):
		for bad in (
			"ftp://x.com", "file:///etc/passwd", "javascript://x", "http://u:p@x.com", "http://x.com/path",
			"http://x.com?a=1", "http://x.com#f", "x.com:0", "x.com:65536", "x.com:abc", "a b.com", "@x.com", 5,
			"http://", "//x.com", "x.com/../y",
		):
			with self.assertRaises(frappe.ValidationError, msg=repr(bad)):
				normalize_pinecone_host(bad)

	def test_index_host_gets_scheme(self):
		self.assertEqual(index_host_for("http://localhost:5080", "localhost:5081"), "http://localhost:5081")
		self.assertEqual(index_host_for("http://l:1", "https://x.io"), "http://x.io")
		self.assertEqual(index_host_for("HTTP://l:1", "https://x.io"), "http://x.io")
		self.assertEqual(index_host_for("HTTP://l:1", "x.io"), "http://x.io")
		self.assertEqual(index_host_for("https://l:1", "https://x.io"), "https://x.io")
		self.assertEqual(index_host_for("http://l:1", "http://x.io"), "http://x.io")
		self.assertEqual(index_host_for(None, "x.pinecone.io"), "x.pinecone.io")


class TestBackendHost(unittest.TestCase):
	def setUp(self):
		self._flags = getattr(frappe.local, "flags", None)
		frappe.local.flags = frappe._dict()
		self._log = getattr(frappe.local, "message_log", None)
		frappe.local.message_log = []

	def tearDown(self):
		frappe.local.flags = self._flags
		frappe.local.message_log = self._log

	def _store(self, **cfg):
		FakePinecone.instances = []
		b = PineconeBackend()
		b.knowledge_source = "ks"
		b.config = {"pinecone_api_key": "k", "pinecone_index_name": "huf-test", "vector_dimension": 1536, "pinecone_namespace": "ns", **cfg}
		with (
			patch.object(pb, "Pinecone", FakePinecone, create=True),
			patch.object(pb, "PineconeVectorStore", MagicMock(), create=True),
			patch.object(pb.frappe, "logger", MagicMock()),
		):
			b._validate_config()
			b._create_vector_store()
		return FakePinecone.instances[0]

	def test_schema_has_host_field(self):
		entry = next(e for e in PineconeBackend.get_advanced_config_schema() if e["key"] == "pinecone_host")
		self.assertEqual(entry["label"], "Pinecone host")
		self.assertFalse(entry.get("secret"))

	def test_no_host_keeps_cloud_default(self):
		c = self._store()
		self.assertIsNone(c.host)
		self.assertEqual(c.index_kwargs["name"], "huf-test")

	def test_host_used_for_client_and_index(self):
		c = self._store(pinecone_host="localhost:5080")
		self.assertEqual(c.host, "https://localhost:5080")
		c = self._store(pinecone_host="http://localhost:5080")
		self.assertEqual(c.host, "http://localhost:5080")
		self.assertEqual(c.index_kwargs["host"], "http://localhost:5081")
		self.assertEqual(c.created, [])  # existing index: nothing created

	def test_bad_host_rejected_at_init(self):
		with self.assertRaises(frappe.ValidationError):
			self._store(pinecone_host="http://u:p@evil.com")

	def test_fake_index_ops(self):
		c = self._store(pinecone_host="http://localhost:5080")
		idx = c.index
		idx.upsert(vectors=[])
		idx.query(vector=[0.1])
		idx.delete(ids=["a"])
		self.assertEqual(idx.calls, ["upsert", "query", "delete"])


class TestConnectionAndMasking(unittest.TestCase):
	def _values(self, host):
		return {"knowledge_type": "pinecone", "advanced_config": {"pinecone_api_key": "sk-secret", "pinecone_host": host, "pinecone_index_name": "huf-test"}}

	def test_probe_uses_host_and_is_read_only(self):
		FakePinecone.instances = []
		with patch("pinecone.Pinecone", FakePinecone):
			out, gb = _call(self._values("pc.example.com"))
		self.assertTrue(out["ok"], out)
		self.assertEqual(FakePinecone.instances[0].host, "https://pc.example.com")
		self.assertEqual(FakePinecone.instances[0].created, [])
		gb.assert_not_called()

	def test_private_host_blocked_by_ssrf_check(self):
		with patch("pinecone.Pinecone", FakePinecone):
			out, _gb = _call(self._values("http://10.0.0.5:5080"), resolved=("10.0.0.5",))
		self.assertFalse(out["ok"])
		self.assertIn("not allowed", out["message"])

	def test_allowlisted_private_host_passes(self):
		with patch("pinecone.Pinecone", FakePinecone):
			out, _gb = _call(self._values("http://localhost:5080"), resolved=("127.0.0.1",), conf={"huf_knowledge_allowed_hosts": ["localhost"]})
		self.assertTrue(out["ok"], out)

	def test_bad_host_gives_validation_message(self):
		with patch("pinecone.Pinecone", FakePinecone):
			out, _gb = _call(self._values("ftp://pc.example.com"))
		self.assertFalse(out["ok"])

	def test_key_stays_masked_host_stays_visible(self):
		self.assertTrue(is_secret_key("pinecone_api_key"))
		self.assertFalse(is_secret_key("pinecone_host"))
		stored = {"pinecone_api_key": "sk-secret", "pinecone_host": "http://localhost:5080"}
		masked = mask_config(stored)
		self.assertEqual(masked["pinecone_api_key"], PLACEHOLDER)
		self.assertEqual(masked["pinecone_host"], "http://localhost:5080")
		merged = merge_placeholders(masked, stored)
		self.assertEqual(merged["pinecone_api_key"], "sk-secret")
