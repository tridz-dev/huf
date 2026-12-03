"""Self-tests for the conformance harness and golden corpus (pure, no backend)."""

import unittest

from huf.ai.knowledge.testing import conformance as c


class TestGoldenCorpus(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.corpus = c.load_corpus()

	def test_size_and_shape(self):
		self.assertEqual(len(self.corpus["chunks"]), 40)
		self.assertEqual(len(self.corpus["queries"]), 12)

	def test_chunk_ids_unique_and_fields_present(self):
		ids = [ch["chunk_id"] for ch in self.corpus["chunks"]]
		self.assertEqual(len(ids), len(set(ids)))
		for ch in self.corpus["chunks"]:
			for key in ("input_id", "input_type", "chunk_index", "text", "metadata"):
				self.assertIn(key, ch)
			self.assertIn("department", ch["metadata"])

	def test_queries_reference_existing_chunks(self):
		ids = {ch["chunk_id"] for ch in self.corpus["chunks"]}
		for q in self.corpus["queries"]:
			self.assertTrue(q["expected"])
			self.assertTrue(set(q["expected"]) <= ids, q)


class TestFakeEmbedding(unittest.TestCase):
	def test_deterministic_normalised_fixed_dim(self):
		a, b = c.fake_embedding("Leave policy"), c.fake_embedding("Leave policy")
		self.assertEqual(a, b)
		self.assertEqual(len(a), c.DIMENSION)
		self.assertAlmostEqual(sum(x * x for x in a), 1.0, places=6)

	def test_shared_words_are_closer(self):
		def cos(x, y):
			return sum(i * j for i, j in zip(x, y, strict=True))

		q = c.fake_embedding("parental leave weeks")
		near = c.fake_embedding("Parental leave offers sixteen weeks of paid absence")
		far = c.fake_embedding("Nightly database snapshots are encrypted")
		self.assertGreater(cos(q, near), cos(q, far))

	def test_empty_text_does_not_divide_by_zero(self):
		self.assertEqual(len(c.fake_embedding("")), c.DIMENSION)


class TestStrictXfail(unittest.TestCase):
	def _case(self, known):
		case = c.BackendConformance()
		case.known_failures = known
		case.skipTest = lambda msg: (_ for _ in ()).throw(unittest.SkipTest(msg))
		case.fail = lambda msg: (_ for _ in ()).throw(AssertionError(msg))
		return case

	def test_failing_case_without_xfail_propagates(self):
		def boom():
			raise AssertionError("x")

		with self.assertRaises(AssertionError):
			self._case({}).run_case("k", boom)

	def test_xfail_turns_failure_into_skip(self):
		def boom():
			raise AssertionError("x")

		with self.assertRaises(unittest.SkipTest):
			self._case({"k": "reason"}).run_case("k", boom)

	def test_unexpected_pass_fails(self):
		with self.assertRaisesRegex(AssertionError, "known_failures"):
			self._case({"k": "reason"}).run_case("k", lambda: None)


if __name__ == "__main__":
	unittest.main()
