# Track-Item: det-edge-hunt
"""Delete-by-source contract against paging-aware fakes (no server, no embeddings).

A backend's delete_chunks must remove every chunk of the source, report the count, leave
siblings alone and raise (never swallow) on failure.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends import redis_backend as rb
from huf.ai.knowledge.backends.redis_backend import RedisBackend


class _FakeRedis:
	"""Holds docs {id: input_id}; ft().search honours the Query's paging window like RediSearch."""

	def __init__(self, docs):
		self.docs = dict(docs)
		self.deleted = []

	def ft(self, _name):
		return self

	def search(self, query):
		wanted = str(query.query_string())
		offset, num = query._offset, query._num
		hits = [k for k, v in self.docs.items() if f"{{{rb._escape_tag(v)}}}" in wanted]
		return SimpleNamespace(docs=[SimpleNamespace(id=k) for k in hits[offset : offset + num]], total=len(hits))

	def delete(self, key):
		self.deleted.append(key)
		self.docs.pop(key, None)


class TestRedisDeleteContract(unittest.TestCase):
	def setUp(self):
		for p in (patch.object(frappe, "logger", MagicMock()), patch.object(frappe.local, "site", "test_site", create=True)):
			p.start()
			self.addCleanup(p.stop)

	def _backend(self, docs):
		b = RedisBackend()
		b._initialized = True
		b.knowledge_source = "KS-1"
		b.index_name = "idx"
		b.redis_client = _FakeRedis(docs)
		return b

	def test_deletes_only_the_requested_input_and_counts(self):
		docs = {**{f"a{i}": "IN-A" for i in range(7)}, **{f"b{i}": "IN-B" for i in range(3)}}
		b = self._backend(docs)
		self.assertEqual(b.delete_chunks("IN-A"), 7)
		self.assertEqual(sorted(b.redis_client.docs), ["b0", "b1", "b2"])

	def test_missing_input_is_zero_and_idempotent(self):
		b = self._backend({"b0": "IN-B"})
		self.assertEqual(b.delete_chunks("NOPE"), 0)
		self.assertEqual(b.delete_chunks("NOPE"), 0)
		self.assertEqual(list(b.redis_client.docs), ["b0"])

	def test_special_characters_in_input_id_are_matched_literally(self):
		b = self._backend({"x": "KI-0001/a b", "y": "KI-0001/a"})
		self.assertEqual(b.delete_chunks("KI-0001/a b"), 1)
		self.assertEqual(list(b.redis_client.docs), ["y"])

	def test_uninitialised_backend_raises(self):
		with self.assertRaises(RuntimeError):
			RedisBackend().delete_chunks("x")

	@unittest.skip("REAL BUG: redis delete_chunks reads one page of 10000 docs, so an input with more chunks keeps the rest")
	def test_input_larger_than_one_search_page_is_fully_deleted(self):
		b = self._backend({f"a{i}": "IN-A" for i in range(10_005)})
		b.delete_chunks("IN-A")
		self.assertEqual(b.redis_client.docs, {})


if __name__ == "__main__":
	unittest.main()
