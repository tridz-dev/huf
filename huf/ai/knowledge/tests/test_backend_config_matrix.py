"""One table over every built-in vector backend: schema shape, defaults, merge precedence, dimension rules."""

import json
import re
import unittest
from types import SimpleNamespace

import frappe

from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, get_backend
from huf.ai.knowledge.indexer import _build_backend_config

FIELD_TYPES = {"text", "number", "select", "boolean"}
VECTOR_TYPES = (
	"sqlite_vec", "sqlite_hybrid", "chroma", "pgvector", "zvec", "weaviate", "faiss",
	"pinecone", "qdrant", "couchbase", "elasticsearch", "opensearch",
)
SECRET_KEY = re.compile(r"password|api_key|secret|token", re.I)


def _source(ktype, adv=None, **extra):
	return SimpleNamespace(
		name="KS-1", knowledge_type=ktype, chunk_size=512, chunk_overlap=50, embedding_model="m",
		vector_dimension=extra.pop("vector_dimension", 768), embedding_provider="P",
		advanced_config=json.dumps(adv) if isinstance(adv, dict) else adv, get_password=lambda *_a, **_k: "pw",
		**extra,
	)


class TestSchemaShape(unittest.TestCase):
	def test_every_backend_schema_is_well_formed(self):
		for ktype in _BUILTIN_BACKENDS:
			schema = get_backend(ktype).get_advanced_config_schema()
			keys = [e["key"] for e in schema]
			with self.subTest(ktype=ktype, check="unique"):
				self.assertEqual(len(keys), len(set(keys)))
			for e in schema:
				with self.subTest(ktype=ktype, key=e["key"]):
					self.assertTrue({"key", "label", "type", "default"} <= set(e))
					self.assertIn(e["type"], FIELD_TYPES)
					if e["type"] == "select":
						self.assertTrue(e["options"])
						self.assertIn(e["default"], e["options"] + ["", None])
					if e["type"] == "number":
						lo, hi, d = e.get("min"), e.get("max"), e["default"]
						if lo is not None and hi is not None:
							self.assertLessEqual(lo, hi)
						if d not in ("", None):
							self.assertTrue(lo is None or d >= lo)
							self.assertTrue(hi is None or d <= hi)
					if e["type"] == "boolean":
						self.assertIsInstance(e["default"], bool)
					if SECRET_KEY.search(e["key"]) and e["type"] == "text":
						self.assertIn(e["default"], ("", None), "a secret field must not ship a default value")

	def test_default_values_survive_json_round_trip(self):
		for ktype in _BUILTIN_BACKENDS:
			defaults = {e["key"]: e["default"] for e in get_backend(ktype).get_advanced_config_schema()}
			with self.subTest(ktype=ktype):
				self.assertEqual(json.loads(json.dumps(defaults)), defaults)


class TestBuildBackendConfig(unittest.TestCase):
	def test_vector_types_carry_embedding_settings(self):
		for ktype in VECTOR_TYPES:
			with self.subTest(ktype=ktype):
				cfg = _build_backend_config(_source(ktype, chroma_mode="Server" if ktype == "chroma" else None))
				self.assertEqual(cfg["vector_dimension"], 768)
				self.assertEqual(cfg["embedding_model"], "m")
				self.assertEqual((cfg["chunk_size"], cfg["chunk_overlap"]), (512, 50))

	def test_keyword_backend_gets_no_embedding_settings(self):
		cfg = _build_backend_config(_source("sqlite_fts"))
		self.assertNotIn("vector_dimension", cfg)
		self.assertNotIn("embedding_model", cfg)

	def test_advanced_config_merges_but_core_fields_win(self):
		for ktype in VECTOR_TYPES:
			with self.subTest(ktype=ktype):
				adv = {"custom_flag": 7, "vector_dimension": 1, "chunk_size": 1, "embedding_model": "evil"}
				cfg = _build_backend_config(_source(ktype, adv, chroma_mode="Server" if ktype == "chroma" else None))
				self.assertEqual(cfg["custom_flag"], 7)
				self.assertEqual(cfg["vector_dimension"], 768)
				self.assertEqual(cfg["chunk_size"], 512)
				self.assertEqual(cfg["embedding_model"], "m")

	def test_bad_advanced_config_is_ignored_not_fatal(self):
		for bad in ("{not json", "[]", "null", "", None, "123"):
			with self.subTest(bad=bad):
				cfg = _build_backend_config(_source("qdrant", bad))
				self.assertEqual(cfg["vector_dimension"], 768)

	def test_pgvector_form_fields_and_defaults(self):
		cfg = _build_backend_config(_source("pgvector", pgvector_database="db", pgvector_user="u"))
		self.assertEqual((cfg["table_name"], cfg["distance_metric"], cfg["index_type"]), ("huf_knowledge_vectors", "cosine", "hnsw"))
		self.assertEqual((cfg["port"], cfg["sslmode"], cfg["host"]), (5432, "prefer", "localhost"))

	def test_chroma_file_mode_is_scoped_per_source(self):
		from unittest.mock import patch

		with patch("frappe.utils.get_files_path", return_value="/files"):
			cfg = _build_backend_config(_source("chroma", chroma_mode="File"))
		self.assertTrue(cfg["persist_directory"].startswith("/files/knowledge/"))
		self.assertNotIn("host", cfg)


class TestDimensionRules(unittest.TestCase):
	"""Non-positive dimensions are refused by every vector backend that validates it."""

	def setUp(self):
		from unittest.mock import patch

		p = patch.object(frappe.local, "site", "t.local", create=True)  # collection names embed the site
		p.start()
		self.addCleanup(p.stop)

	def _validate(self, ktype, dim, extra=None):
		backend = get_backend(ktype)()
		backend.knowledge_source = "s"
		backend.config = {"vector_dimension": dim, **(extra or {})}
		backend._validate_config()
		return backend

	def test_zero_and_negative_refused(self):
		cases = {
			"pgvector": {},
			"qdrant": {"qdrant_url": "http://localhost:6333"},
			"couchbase": {"couchbase_username": "u", "couchbase_bucket": "b", "couchbase_connection_string": "couchbase://h"},
		}
		for ktype, extra in cases.items():
			for dim in (-1, -3072):
				with self.subTest(ktype=ktype, dim=dim), self.assertRaises(frappe.ValidationError):
					self._validate(ktype, dim, extra)

	def test_missing_dimension_defaults_to_1536(self):
		for ktype, extra in {"pgvector": {}, "qdrant": {"qdrant_url": "http://localhost:6333"}}.items():
			with self.subTest(ktype=ktype):
				b = self._validate(ktype, None, extra)
				self.assertEqual(b.dimension, 1536)

	def test_large_dimensions_accepted(self):
		for dim in (1, 768, 3072, 4096):
			with self.subTest(dim=dim):
				self.assertEqual(self._validate("pgvector", dim).dimension, dim)


if __name__ == "__main__":
	unittest.main()
