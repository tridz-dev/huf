"""pgvector vector/halfvec boundary and rebuild direction, table driven, no database."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.backends import pgvector_backend as pb
from huf.ai.knowledge.backends.pgvector_backend import PGVectorBackend


def _with_halfvec(*, use_halfvec=False, **kwargs):
	"""from_params stand-in whose signature advertises use_halfvec."""


def _without_halfvec(**kwargs):
	"""from_params stand-in of an older llama-index adapter."""


class _Base(unittest.TestCase):
	def setUp(self):
		self.backend = PGVectorBackend()
		self.backend.knowledge_source = "src"
		self.logger = MagicMock()
		for p in (
			patch.object(frappe, "logger", return_value=self.logger),
			patch.object(PGVectorBackend, "_get_database_params", return_value={"host": "h"}),
		):
			p.start()
			self.addCleanup(p.stop)
		self.notes = []
		p = patch("huf.ai.knowledge.library.search_note.set_search_note", lambda s, n: self.notes.append(n))
		p.start()
		self.addCleanup(p.stop)

	def params(self, dim, *, existing=None, store=_with_halfvec, **cfg):
		self.backend.dimension = dim
		self.backend.config = {"index_type": "hnsw", "distance_metric": "cosine", **cfg}
		holder = MagicMock()
		holder.from_params = store
		with (
			patch.object(pb, "PGVectorStore", holder),
			patch.object(PGVectorBackend, "_get_existing_embedding_column_type", return_value=existing),
		):
			return self.backend._get_connection_params()


class TestIndexChoiceByDimension(_Base):
	def test_new_table_boundaries(self):
		# dim -> (use_halfvec, indexed)
		table = {
			1: (False, True), 768: (False, True), 1999: (False, True), 2000: (False, True),
			2001: (True, True), 3072: (True, True), 4000: (True, True),
			4001: (False, False), 8000: (False, False),
		}
		for dim, (half, indexed) in table.items():
			with self.subTest(dim=dim):
				p = self.params(dim)
				self.assertEqual(p.get("use_halfvec", False), half)
				self.assertEqual("hnsw_kwargs" in p, indexed)
				if indexed:
					want = "halfvec_cosine_ops" if half else "vector_cosine_ops"
					self.assertEqual(p["hnsw_kwargs"]["hnsw_dist_method"], want)
				self.assertEqual(p["embed_dim"], dim)

	def test_note_set_only_when_index_skipped(self):
		self.params(768)
		self.params(4001)
		self.assertIsNone(self.notes[0])
		self.assertIn("4001", self.notes[1])

	def test_distance_metrics_map_to_halfvec_ops(self):
		for metric, ops in {"cosine": "cosine", "l2": "l2", "inner_product": "ip"}.items():
			with self.subTest(metric=metric):
				self.assertEqual(
					self.params(3072, distance_metric=metric)["hnsw_kwargs"]["hnsw_dist_method"], f"halfvec_{ops}_ops"
				)
				self.assertEqual(
					self.params(768, distance_metric=metric)["hnsw_kwargs"]["hnsw_dist_method"], f"vector_{ops}_ops"
				)

	def test_existing_table_type_wins_above_2000(self):
		self.assertTrue(self.params(3072, existing="halfvec")["use_halfvec"])
		skipped = self.params(3072, existing="vector")
		self.assertNotIn("hnsw_kwargs", skipped)
		self.assertNotIn("use_halfvec", skipped)

	def test_existing_halfvec_table_at_4001_still_indexed_as_halfvec(self):
		# Documents current behaviour: an existing halfvec table is trusted as is.
		self.assertTrue(self.params(4001, existing="halfvec")["use_halfvec"])

	def test_old_adapter_without_halfvec_skips_index(self):
		p = self.params(3072, store=_without_halfvec)
		self.assertNotIn("hnsw_kwargs", p)
		self.assertNotIn("use_halfvec", p)

	def test_non_hnsw_index_never_builds_hnsw_kwargs(self):
		for dim in (768, 3072, 5000):
			with self.subTest(dim=dim):
				p = self.params(dim, index_type="none")
				self.assertNotIn("hnsw_kwargs", p)
				self.assertNotIn("use_halfvec", p)

	def test_hnsw_numeric_defaults_and_overrides(self):
		d = self.params(768)["hnsw_kwargs"]
		self.assertEqual((d["hnsw_m"], d["hnsw_ef_construction"], d["hnsw_ef_search"]), (16, 64, 40))
		o = self.params(768, hnsw_m="32", hnsw_ef_construction=100, hnsw_ef_search=10)["hnsw_kwargs"]
		self.assertEqual((o["hnsw_m"], o["hnsw_ef_construction"], o["hnsw_ef_search"]), (32, 100, 10))

	def test_sslmode_never_reaches_from_params(self):
		with patch.object(PGVectorBackend, "_get_database_params", return_value={"host": "h", "sslmode": "require"}):
			self.assertNotIn("sslmode", self.params(768))


class TestRebuildDirection(unittest.TestCase):
	def setUp(self):
		for p in (
			patch.object(frappe.local, "site", "t.local", create=True),
			patch.object(frappe, "logger", return_value=MagicMock()),
		):
			p.start()
			self.addCleanup(p.stop)

	def _backend(self, live, others, dim):
		b = PGVectorBackend()
		b.table_name, b.dimension, b.knowledge_source = "t", dim, "src"
		engine = MagicMock()
		engine.begin.return_value.__enter__.return_value.execute.return_value.scalar.return_value = others
		for p in (
			patch.object(PGVectorBackend, "_existing_table_dimension", return_value=live),
			patch.object(PGVectorBackend, "_get_sqlalchemy_url", return_value="postgresql://x"),
			patch.object(pb, "create_engine", return_value=engine),
		):
			p.start()
			self.addCleanup(p.stop)
		return b, engine

	def test_direction_matrix(self):
		# (live column width, configured width, rows of others) -> needs rebuild
		cases = [
			(3072, 768, 0, True), (768, 3072, 0, True), (768, 768, 0, False), (3072, 3072, 0, False),
			(None, 768, 0, False), (1536, 2001, 0, True), (2001, 2000, 0, True),
		]
		for live, dim, others, want in cases:
			with self.subTest(live=live, dim=dim):
				b, engine = self._backend(live, others, dim)
				self.assertEqual(b._dimension_rebuild_needed(), want)

	def test_shared_table_refused_in_both_directions_and_not_dropped(self):
		for live, dim in ((3072, 768), (768, 3072)):
			with self.subTest(live=live):
				b, engine = self._backend(live, 3, dim)
				with self.assertRaises(frappe.ValidationError):
					b._dimension_rebuild_needed()
				engine.dispose.assert_called()
				sql = [str(c.args[0]) for c in engine.begin.return_value.__enter__.return_value.execute.call_args_list]
				self.assertFalse(any("DROP" in s for s in sql))

	def test_rebuild_refuses_when_rows_arrived_before_drop(self):
		b, engine = self._backend(3072, 5, 768)
		b._create_vector_store = MagicMock()
		with self.assertRaises(frappe.ValidationError):
			b._rebuild_table()
		sql = [str(c.args[0]) for c in engine.begin.return_value.__enter__.return_value.execute.call_args_list]
		self.assertFalse(any("DROP" in s for s in sql))
		b._create_vector_store.assert_not_called()
		engine.dispose.assert_called_once()

	def test_rebuild_recreates_store_at_new_width(self):
		b, engine = self._backend(3072, 0, 768)
		b._create_vector_store = MagicMock(return_value="store")
		with patch("llama_index.core.StorageContext.from_defaults", return_value="ctx"):
			b._rebuild_table()
		self.assertEqual((b.vector_store, b.storage_context), ("store", "ctx"))
		engine.dispose.assert_called_once()


class TestDimensionCheckFailureIsSafe(unittest.TestCase):
	def test_catalog_error_means_no_rebuild(self):
		b = PGVectorBackend()
		b.table_name, b.dimension = "t", 768
		with (
			patch.object(PGVectorBackend, "_get_sqlalchemy_url", return_value="postgresql://x"),
			patch.object(pb, "create_engine", side_effect=RuntimeError("down")),
			patch.object(frappe, "logger", return_value=MagicMock()),
		):
			self.assertIsNone(b._existing_table_dimension())
			self.assertFalse(b._dimension_rebuild_needed())


if __name__ == "__main__":
	unittest.main()
