"""D3: single-document delete must open the backend with the source's real config."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.knowledge import hooks
from huf.ai.knowledge.api import inputs


class _Backend:
	seen = []

	def initialize(self, name, config):
		_Backend.seen.append((name, config))

	def delete_chunks(self, input_id):
		return 1


def _source(**kw):
	base = dict(
		name="S1", knowledge_type="chroma", chunk_size=512, chunk_overlap=50, embedding_model="m",
		vector_dimension=3, embedding_provider="p", chroma_mode="Server", chroma_host="chroma.example",
		chroma_port=8001, chroma_ssl=False, advanced_config="{}",
	)
	base.update(kw)
	return SimpleNamespace(get_password=lambda *_a, **_k: "", **base)


class TestDeleteUsesSourceConfig(unittest.TestCase):
	def setUp(self):
		_Backend.seen = []

	def _delete_input(self, source):
		doc = SimpleNamespace(name="IN1", knowledge_source=source.name)
		with (
			patch.object(hooks.frappe, "get_doc", return_value=source),
			patch("huf.ai.knowledge.backends.get_backend", return_value=_Backend),
			patch("huf.ai.knowledge.indexer.update_source_stats"),
			patch.object(hooks, "recompute_source_status"),
			patch.object(hooks.frappe, "log_error") as log_error,
		):
			hooks.on_knowledge_input_deleted(doc, "on_trash")
		return log_error

	def test_chroma_server_delete_gets_host_and_port(self):
		self._delete_input(_source())
		name, config = _Backend.seen[0]
		self.assertEqual(name, "S1")
		self.assertEqual(config["host"], "chroma.example")
		self.assertEqual(config["port"], 8001)
		self.assertNotIn("persist_directory", config)

	def test_weaviate_delete_receives_advanced_config(self):
		src = _source(knowledge_type="weaviate", advanced_config='{"weaviate_host": "wv.example"}')
		self._delete_input(src)
		self.assertEqual(_Backend.seen[0][1].get("weaviate_host"), "wv.example")

	def test_single_and_bulk_paths_build_the_same_config(self):
		src = _source()
		self._delete_input(src)
		with patch("huf.ai.knowledge.backends.get_backend", return_value=_Backend):
			inputs._open_backend(src)
		self.assertEqual(_Backend.seen[0], _Backend.seen[1])
