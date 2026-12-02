# ruff: noqa: BLE001
"""Shared conformance suite for knowledge backends.

A backend test module adds a few lines::

	class TestSQLiteFTSConformance(BackendConformance, unittest.TestCase):
		backend_module = "huf.ai.knowledge.backends.sqlite_fts"
		backend_class = "SQLiteFTSBackend"
		expected = {"equality_filter": True, ...}

``expected`` declares the capabilities the backend is meant to have; the suite
checks that measured behaviour (``measure_capabilities``) matches it, so later
PRs (filters, rerank, parent expansion) can flip a flag and see every backend
verified the same way. Cases that currently fail for a known reason go in
``known_failures`` as ``{case: "reason / ticket"}``: they are reported as skipped
(xfail) and become failures if they start passing, so the list cannot rot.

Everything runs offline: embeddings are deterministic hashed bag-of-words
vectors and the site files directory is a temporary folder.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import re
import shutil
import tempfile
from unittest.mock import MagicMock, patch

import frappe

CORPUS_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "corpus.json")
DIMENSION = 64
GOLDEN_TOP_K = 3

_TOKEN = re.compile(r"[a-z0-9]+")


def load_corpus() -> dict:
	with open(CORPUS_PATH, encoding="utf-8") as fh:
		return json.load(fh)


def fake_embedding(text: str, dimension: int = DIMENSION) -> list[float]:
	"""Deterministic L2-normalised hashed bag-of-words embedding.

	Texts sharing words get high cosine similarity, which is enough for the
	golden queries to be meaningful without any network or model.
	"""
	vec = [0.0] * dimension
	for token in _TOKEN.findall(str(text).lower()):
		digest = hashlib.sha256(token.encode("utf-8")).digest()
		vec[int.from_bytes(digest[:4], "big") % dimension] += 1.0
	norm = math.sqrt(sum(v * v for v in vec)) or 1.0
	return [v / norm for v in vec]


def fake_embeddings(texts, **_kwargs) -> list[list[float]]:
	return [fake_embedding(t) for t in texts]


def fake_embedding_single(text, **_kwargs) -> list[float]:
	return fake_embedding(text)


def _result_ids(results) -> list[str]:
	return [r.chunk_id for r in results]


class BackendConformance:
	"""Mixin: combine with ``unittest.TestCase`` in a per-backend test module."""

	backend_module: str = ""
	backend_class: str = ""
	backend_config: dict = {}  # noqa: RUF012
	# Declared capabilities. Keys: equality_filter, get_chunks (bool),
	# unknown_filter ("empty" | "ignored"), delete_idempotent (bool),
	# score_descending (bool).
	expected: dict = {}  # noqa: RUF012
	known_failures: dict = {}  # noqa: RUF012
	min_golden_recall: float = 1.0
	# Return a reason string to skip when the runtime lacks what the backend needs.
	skip_reason: str | None = None

	@classmethod
	def setUpClass(cls):
		if cls.skip_reason:
			import unittest

			raise unittest.SkipTest(cls.skip_reason)
		cls.corpus = load_corpus()

	def setUp(self):
		self._tmp = tempfile.mkdtemp(prefix="huf_conformance_")
		module = importlib.import_module(self.backend_module)
		patches = [
			patch.object(module, "get_files_path", lambda *a, **k: self._tmp),
			patch("huf.ai.knowledge.embedding.resolve_embedding_config", return_value={"model": "fake"}),
			patch("huf.ai.knowledge.embedding.get_embeddings", side_effect=fake_embeddings),
			patch("huf.ai.knowledge.embedding.get_embedding", side_effect=fake_embedding_single),
			patch.object(frappe, "logger", MagicMock()),
		]
		try:
			import sqlite_vec

			real_load = sqlite_vec.load

			def load_with_extensions_enabled(conn):
				# Stock CPython blocks loadable extensions until enabled.
				conn.enable_load_extension(True)
				return real_load(conn)

			patches.append(patch.object(sqlite_vec, "load", load_with_extensions_enabled))
		except ImportError:
			pass
		for p in patches:
			p.start()
			self.addCleanup(p.stop)
		self._bind_frappe_local()
		self.addCleanup(shutil.rmtree, self._tmp, True)
		self._module = module

	# ---- helpers -------------------------------------------------------

	def _bind_frappe_local(self):
		"""Minimal frappe.local so backends run without a site; restored on cleanup."""
		missing = object()
		saved = {}
		for attr, value in (("site", "conformance_site"), ("message_log", [])):
			saved[attr] = getattr(frappe.local, attr, missing)
			setattr(frappe.local, attr, value)
		# frappe.local.flags is left alone: replacing it leaks into later DB tests.

		def restore():
			for attr, old in saved.items():
				if old is missing:
					try:
						delattr(frappe.local, attr)
					except AttributeError:
						pass
				else:
					setattr(frappe.local, attr, old)

		self.addCleanup(restore)

	def make_backend(self, source: str = "Conformance Source A"):
		backend = getattr(self._module, self.backend_class)()
		config = {"vector_dimension": DIMENSION, "embedding_model": "fake", **self.backend_config}
		backend.initialize(source, config)
		return backend

	def loaded_backend(self, source: str = "Conformance Source A"):
		backend = self.make_backend(source)
		backend.add_chunks([dict(c) for c in self.corpus["chunks"]])
		return backend

	def run_case(self, case: str, fn):
		"""Run ``fn``; honour ``known_failures`` as a strict xfail."""
		reason = self.known_failures.get(case)
		if not reason:
			fn()
			return
		try:
			fn()
		except AssertionError:
			self.skipTest(f"xfail [{case}]: {reason}")
		self.fail(f"case {case!r} is in known_failures but passed; remove it ({reason})")

	# ---- capability probing -------------------------------------------

	def measure_capabilities(self) -> dict:
		"""Probe behaviour without asserting; consumed by later PRs and CI output."""
		backend = self.loaded_backend()
		report: dict = {"backend": self.backend_class}

		hits, rr = 0, 0.0
		for q in self.corpus["queries"]:
			ids = _result_ids(backend.search(q["query"], top_k=GOLDEN_TOP_K))
			expected = q["expected"][0]
			if expected in ids:
				hits += 1
				rr += 1.0 / (ids.index(expected) + 1)
		n = len(self.corpus["queries"])
		report["golden_recall_at_3"] = round(hits / n, 3)
		report["golden_mrr"] = round(rr / n, 3)

		try:
			eq = backend.search("leave policy", top_k=50, filters={"department": "hr"})
			depts = {(r.metadata or {}).get("department") for r in eq}
			report["equality_filter"] = bool(eq) and depts == {"hr"}
		except Exception:
			report["equality_filter"] = False

		try:
			unk = backend.search("leave policy", top_k=50, filters={"no_such_field": "zzz"})
			report["unknown_filter"] = "empty" if not unk else "ignored"
		except Exception:
			report["unknown_filter"] = "error"

		res = backend.search("password credentials", top_k=10)
		scores = [r.score for r in res]
		report["score_descending"] = scores == sorted(scores, reverse=True)

		report["get_chunks"] = backend.get_chunks("leave-policy", 0, 10) is not None
		backend.delete_chunks("leave-policy")
		report["delete_idempotent"] = backend.delete_chunks("leave-policy") == 0
		return report

	# ---- cases ----------------------------------------------------------

	def test_add_and_stats(self):
		backend = self.make_backend()
		self.assertEqual(backend.add_chunks([]), 0)
		added = backend.add_chunks([dict(c) for c in self.corpus["chunks"]])
		self.assertEqual(added, len(self.corpus["chunks"]))
		self.assertEqual(backend.get_stats()["chunk_count"], len(self.corpus["chunks"]))

	def test_golden_queries(self):
		def check():
			backend = self.loaded_backend()
			misses = []
			hits = 0
			for q in self.corpus["queries"]:
				ids = _result_ids(backend.search(q["query"], top_k=GOLDEN_TOP_K))
				if q["expected"][0] in ids:
					hits += 1
				else:
					misses.append((q["id"], q["expected"][0], ids))
			recall = hits / len(self.corpus["queries"])
			self.assertGreaterEqual(recall, self.min_golden_recall, f"misses: {misses}")

		self.run_case("golden_queries", check)

	def test_top_k_and_empty_query(self):
		backend = self.loaded_backend()
		self.assertEqual(backend.search("", top_k=5), [])
		self.assertEqual(backend.search("   ", top_k=5), [])
		results = backend.search("policy requirements training review", top_k=2)
		self.assertLessEqual(len(results), 2)

	def test_deterministic_ordering(self):
		backend = self.loaded_backend()
		for q in self.corpus["queries"][:4]:
			first = _result_ids(backend.search(q["query"], top_k=5))
			second = _result_ids(backend.search(q["query"], top_k=5))
			self.assertEqual(first, second)

	def test_score_ordering(self):
		def check():
			backend = self.loaded_backend()
			scores = [r.score for r in backend.search("password credentials", top_k=10)]
			self.assertTrue(scores)
			self.assertEqual(scores, sorted(scores, reverse=True))

		self.run_case("score_ordering", check)

	def test_delete_by_input_is_idempotent(self):
		def check():
			backend = self.loaded_backend()
			total = len(self.corpus["chunks"])
			self.assertEqual(backend.delete_chunks("leave-policy"), 5)
			self.assertEqual(backend.get_stats()["chunk_count"], total - 5)
			self.assertEqual(backend.delete_chunks("leave-policy"), 0)
			self.assertEqual(backend.delete_chunks("never-existed"), 0)
			ids = _result_ids(backend.search("parental leave sixteen weeks caregivers", top_k=10))
			self.assertFalse([i for i in ids if i.startswith("leave-policy-")])
			# unrelated input untouched
			self.assertIn(
				"password-security-1", _result_ids(backend.search("multifactor authentication VPN", top_k=3))
			)

		self.run_case("delete_idempotent", check)

	def test_clear(self):
		backend = self.loaded_backend()
		backend.clear()
		self.assertEqual(backend.get_stats()["chunk_count"], 0)
		self.assertEqual(backend.search("password", top_k=5), [])
		backend.clear()  # clearing an empty backend must not raise
		self.assertEqual(backend.add_chunks([dict(self.corpus["chunks"][0])]), 1)

	def test_readd_same_chunk_ids_does_not_duplicate(self):
		def check():
			backend = self.loaded_backend()
			backend.add_chunks([dict(c) for c in self.corpus["chunks"][:5]])
			self.assertEqual(backend.get_stats()["chunk_count"], len(self.corpus["chunks"]))

		self.run_case("readd_idempotent", check)

	def test_source_isolation(self):
		a = self.make_backend("Conformance Source A")
		b = self.make_backend("Conformance Source B")
		a.add_chunks([dict(c) for c in self.corpus["chunks"]])
		b.add_chunks(
			[
				{
					"chunk_id": "b-only-0",
					"input_id": "b-input",
					"input_type": "Text",
					"source_title": "Other",
					"chunk_index": 0,
					"text": "zebracorn quarterly secret roadmap",
					"metadata": {"department": "it", "year": 2025},
				}
			]
		)
		self.assertEqual(b.get_stats()["chunk_count"], 1)
		self.assertEqual(a.get_stats()["chunk_count"], len(self.corpus["chunks"]))
		self.assertNotIn("b-only-0", _result_ids(a.search("zebracorn quarterly secret roadmap", top_k=50)))
		leaked = [i for i in _result_ids(b.search("leave policy password", top_k=50)) if i != "b-only-0"]
		self.assertEqual(leaked, [])
		# deleting in one source never touches the other
		b.delete_chunks("leave-policy")
		self.assertEqual(a.get_stats()["chunk_count"], len(self.corpus["chunks"]))

	def test_equality_filter(self):
		if not self.expected.get("equality_filter"):
			self.skipTest("backend does not declare equality filter support")

		def check():
			backend = self.loaded_backend()
			results = backend.search("policy", top_k=50, filters={"department": "finance"})
			self.assertTrue(results)
			self.assertEqual({(r.metadata or {}).get("department") for r in results}, {"finance"})
			both = backend.search("policy", top_k=50, filters={"department": "hr", "year": 2024})
			self.assertTrue(both)
			for r in both:
				self.assertEqual(r.metadata["department"], "hr")
				self.assertEqual(r.metadata["year"], 2024)

		self.run_case("equality_filter", check)

	def test_unknown_filter_behaviour(self):
		backend = self.loaded_backend()
		expected = self.expected.get("unknown_filter", "empty")
		if expected == "error":
			with self.assertRaises(Exception):
				backend.search("leave policy", top_k=50, filters={"no_such_field": "zzz"})
			return
		results = backend.search("leave policy", top_k=50, filters={"no_such_field": "zzz"})
		if expected == "empty":
			self.assertEqual(results, [])
		else:
			self.assertTrue(results, "backend declared to ignore unknown filters but returned nothing")

	def test_get_chunks_optional(self):
		backend = self.loaded_backend()
		page = backend.get_chunks("leave-policy", 0, 3)
		if not self.expected.get("get_chunks"):
			self.assertIsNone(page)
			return
		self.assertIsNotNone(page)
		chunks, total = page
		self.assertEqual(total, 5)
		self.assertEqual(len(chunks), 3)
		self.assertEqual([c.metadata["chunk_index"] for c in chunks], [0, 1, 2])
		tail, _total = backend.get_chunks("leave-policy", 3, 10)
		self.assertEqual(len(tail), 2)
		self.assertEqual(backend.get_chunks("never-existed", 0, 10)[1], 0)

	def test_capability_report_matches_declaration(self):
		report = self.measure_capabilities()
		print(f"\n[capability-report] {json.dumps(report, sort_keys=True)}")
		for key, want in self.expected.items():
			if key in self.known_failures:
				continue
			self.assertEqual(report.get(key), want, f"declared {key}={want!r}, measured {report}")
