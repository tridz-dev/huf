"""Couchbase similarity setting: accepted values, rejected values, default, and what the index body carries."""

import unittest

import frappe

from huf.ai.knowledge.backends.couchbase_backend import config as cfg
from huf.ai.knowledge.backends.couchbase_backend.config import SIMILARITIES, parse_settings


def _conf(**extra):
	return {"couchbase_username": "u", "couchbase_bucket": "b", "couchbase_connection_string": "couchbase://h", **extra}


def _parse(**extra):
	return parse_settings(_conf(**extra), "src", "site")


class TestSimilarity(unittest.TestCase):
	def test_accepted_values(self):
		self.assertEqual(SIMILARITIES, ("cosine", "dot_product", "l2_norm"))
		for value in SIMILARITIES:
			with self.subTest(value=value):
				self.assertEqual(_parse(couchbase_similarity=value).similarity, value)

	def test_default_is_cosine_when_missing_or_blank(self):
		for conf in ({}, {"couchbase_similarity": ""}, {"couchbase_similarity": None}, {"couchbase_similarity": "  "}):
			with self.subTest(conf=conf):
				self.assertEqual(_parse(**conf).similarity, "cosine")

	def test_junk_rejected_with_the_allowed_list(self):
		for junk in ("euclidean", "COSINE", "l2", "dot", "cosine;drop", "1", "cos ine"):
			with self.subTest(junk=junk), self.assertRaises(frappe.ValidationError) as ctx:
				_parse(couchbase_similarity=junk)
			self.assertIn("dot_product", str(ctx.exception))

	def test_schema_offers_exactly_the_accepted_values_and_mentions_server_8(self):
		entry = next(e for e in cfg.advanced_config_schema() if e["key"] == "couchbase_similarity")
		self.assertEqual(entry["options"], list(SIMILARITIES))
		self.assertEqual(entry["default"], "cosine")
		self.assertIn("8.0", entry["help_text"])

	def test_similarity_does_not_alter_other_settings(self):
		base = _parse()
		for value in SIMILARITIES:
			s = _parse(couchbase_similarity=value)
			self.assertEqual((s.bucket, s.collection, s.index_name, s.dimension), (base.bucket, base.collection, base.index_name, base.dimension))

	def test_dimension_rules(self):
		self.assertEqual(_parse(vector_dimension=3072).dimension, 3072)
		self.assertEqual(_parse().dimension, 1536)
		with self.assertRaises(frappe.ValidationError):
			_parse(vector_dimension=-1)


if __name__ == "__main__":
	unittest.main()
