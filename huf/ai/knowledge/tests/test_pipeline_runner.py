"""Ingestion pipeline contract: runner order, error policy, trace, hash, legacy equivalence (pure)."""

import types
import unittest
from unittest.mock import patch

from huf.ai.knowledge.pipeline import registry as reg
from huf.ai.knowledge.pipeline.base import PipelineChunk, Stage, StageContext, StageError, validate_config
from huf.ai.knowledge.pipeline.runner import (
	compute_pipeline_hash,
	is_stale,
	resolve_stages,
	run_pipeline,
)

CALLS: list = []


class UpperStage(Stage):
	name = "t_upper"
	phase = "preprocess"
	version = "1"

	def apply(self, doc, ctx, config):
		CALLS.append(self.name)
		doc.text = doc.text.upper()


class BoomStage(Stage):
	name = "t_boom"
	phase = "enrich"
	version = "1"

	def apply(self, doc, ctx, config):
		CALLS.append(self.name)
		raise RuntimeError("kaboom")


class TagStage(Stage):
	name = "t_tag"
	phase = "enrich"
	version = "2"
	config_schema = {"tag": {"type": "string", "default": "x", "enum": ["x", "y"]}, "n": {"type": "integer"}}

	def apply(self, doc, ctx, config):
		CALLS.append(self.name)
		for c in doc.chunks:
			c.metadata["tag"] = config["tag"]


def row(stage, phase, idx=1, enabled=1, on_error="fail", config=None):
	return {"stage": stage, "phase": phase, "idx": idx, "enabled": enabled, "on_error": on_error, "config": config}


def _extract(pdoc):
	CALLS.append("extract")
	pdoc.text = "Hello world. Second."
	pdoc.title = "T"
	pdoc.character_count = len(pdoc.text)


def _chunk(pdoc):
	CALLS.append("chunk")
	pdoc.chunks.append(PipelineChunk(pdoc.text, 0, 0, len(pdoc.text)))


def _run(rows):
	CALLS.clear()
	with patch.object(reg, "_BUILTINS", {**reg._BUILTINS, **{c.name: c for c in (UpperStage, BoomStage, TagStage)}}):
		specs = resolve_stages(rows)
		return run_pipeline(specs, StageContext(), _extract, _chunk), specs


class TestRunner(unittest.TestCase):
	def test_empty_is_legacy_flow(self):
		pdoc, specs = _run([])
		self.assertEqual(CALLS, ["extract", "chunk"])
		self.assertEqual(pdoc.chunks[0].text, "Hello world. Second.")
		self.assertEqual([t["stage"] for t in pdoc.trace], ["builtin:extract", "builtin:chunk"])

	def test_phase_order_and_idx_order(self):
		_run([row("t_tag", "enrich", 3), row("t_upper", "preprocess", 1), row("noop", "preprocess", 2)])
		self.assertEqual(CALLS, ["extract", "t_upper", "chunk", "t_tag"])

	def test_stage_modifies_doc(self):
		pdoc, _ = _run([row("t_upper", "preprocess")])
		self.assertEqual(pdoc.chunks[0].text, "HELLO WORLD. SECOND.")

	def test_disabled_stage_skipped_and_not_in_hash(self):
		_, specs = _run([row("t_upper", "preprocess", enabled=0)])
		self.assertEqual(CALLS, ["extract", "chunk"])
		self.assertEqual(compute_pipeline_hash(specs, 512, 50), compute_pipeline_hash([], 512, 50))

	def test_fail_policy_raises_with_trace(self):
		with self.assertRaises(StageError) as cm:
			_run([row("t_boom", "enrich", on_error="fail")])
		self.assertEqual(cm.exception.trace[-1]["status"], "failed")

	def test_skip_and_warn_policies_continue(self):
		for policy, status in (("skip", "skipped"), ("warn", "warned")):
			pdoc, _ = _run([row("t_boom", "enrich", on_error=policy)])
			self.assertEqual(pdoc.trace[-1]["status"], status)
			self.assertEqual(len(pdoc.chunks), 1)

	def test_extract_stage_suppresses_default_extractor(self):
		class Ext(Stage):
			name = "t_ext"
			phase = "extract"

			def apply(self, doc, ctx, config):
				doc.text = "from stage"

		CALLS.clear()
		with patch.object(reg, "_BUILTINS", {**reg._BUILTINS, "t_ext": Ext}):
			pdoc = run_pipeline(resolve_stages([row("t_ext", "extract")]), StageContext(), _extract, _chunk)
		self.assertNotIn("extract", CALLS)
		self.assertEqual(pdoc.chunks[0].text, "from stage")

	def test_chunk_metadata_from_enrich(self):
		pdoc, _ = _run([row("t_tag", "enrich", config='{"tag": "y"}')])
		self.assertEqual(pdoc.chunks[0].metadata, {"tag": "y"})


class TestResolveAndConfig(unittest.TestCase):
	def test_unknown_stage(self):
		with self.assertRaisesRegex(ValueError, "Unknown"):
			resolve_stages([row("nope", "enrich")])

	def test_phase_mismatch(self):
		with self.assertRaisesRegex(ValueError, "phase"):
			resolve_stages([row("noop", "enrich")])

	def test_bad_policy(self):
		with self.assertRaisesRegex(ValueError, "policy"):
			resolve_stages([row("noop", "preprocess", on_error="explode")])

	def test_config_validation(self):
		schema = TagStage.config_schema
		self.assertEqual(validate_config(schema, {}), {"tag": "x"})
		for bad in ({"tag": "z"}, {"n": "1"}, {"n": True}, {"zzz": 1}, []):
			with self.assertRaises(ValueError):
				validate_config(schema, bad)

	def test_invalid_json_config(self):
		with self.assertRaises(ValueError):
			resolve_stages([row("noop", "preprocess", config="{not json")])

	def test_config_never_executes_code(self):
		with self.assertRaises(ValueError):
			resolve_stages([row("noop", "preprocess", config='{"__import__": "os"}')])


class TestHash(unittest.TestCase):
	def test_stable_and_order_of_config_keys_irrelevant(self):
		a = resolve_stages([row("noop", "preprocess", config='{"label": "a"}')])
		b = resolve_stages([row("noop", "preprocess", config='{"label": "a"}')])
		self.assertEqual(compute_pipeline_hash(a, 512, 50), compute_pipeline_hash(b, 512, 50))

	def test_noop_stage_changes_hash_not_chunks(self):
		base, _ = _run([])
		with_noop, specs = _run([row("noop", "preprocess")])
		self.assertEqual([c.text for c in base.chunks], [c.text for c in with_noop.chunks])
		self.assertNotEqual(compute_pipeline_hash(specs, 512, 50), compute_pipeline_hash([], 512, 50))

	def test_chunk_settings_and_config_change_hash(self):
		s1 = resolve_stages([row("noop", "preprocess", config='{"label": "a"}')])
		s2 = resolve_stages([row("noop", "preprocess", config='{"label": "b"}')])
		self.assertNotEqual(compute_pipeline_hash(s1, 512, 50), compute_pipeline_hash(s2, 512, 50))
		self.assertNotEqual(compute_pipeline_hash(s1, 512, 50), compute_pipeline_hash(s1, 256, 50))

	def test_stage_version_bump_changes_hash(self):
		s = resolve_stages([row("noop", "preprocess")])
		h1 = compute_pipeline_hash(s, 1, 1)
		with patch.object(reg.NoopStage, "version", "2"):
			h2 = compute_pipeline_hash(resolve_stages([row("noop", "preprocess")]), 1, 1)
		self.assertNotEqual(h1, h2)

	def test_is_stale(self):
		self.assertFalse(is_stale(None, "a"))
		self.assertFalse(is_stale("", "a"))
		self.assertFalse(is_stale("a", "a"))
		self.assertTrue(is_stale("a", "b"))


class TestHookRegistry(unittest.TestCase):
	def test_hook_stage_loaded_builtin_wins_bad_paths_skipped(self):
		paths = [
			f"{__name__}.UpperStage",
			f"{__name__}.UpperStage",
			"does.not.exist.Cls",
			f"{__name__}.CALLS",
		]
		with patch.object(reg, "_hook_paths", return_value=paths), patch.object(reg, "_log_error"):
			registry = reg.get_registry()
		self.assertIs(registry["t_upper"], UpperStage)
		self.assertIn("noop", registry)

	def test_hook_cannot_shadow_builtin(self):
		class Fake(Stage):
			name = "noop"
			phase = "preprocess"

			def apply(self, doc, ctx, config):
				pass

		globals()["Fake"] = Fake
		with patch.object(reg, "_hook_paths", return_value=[f"{__name__}.Fake"]):
			self.assertIs(reg.get_registry()["noop"], reg.NoopStage)


class TestIndexerEquivalence(unittest.TestCase):
	"""Golden: empty stage list reproduces the legacy extract -> chunk -> metadata output."""

	TEXT = "First sentence. " * 80 + "\f" + "Second page text. " * 60

	def _legacy(self, indexer, doc, source, extracted):
		from huf.ai.knowledge.chunkers.sentence import chunk_text
		from huf.ai.knowledge.pages import chunk_metadata

		out = []
		for c in chunk_text(text=extracted.text, chunk_size=source.chunk_size or 512, chunk_overlap=source.chunk_overlap or 50):
			out.append(
				{
					"input_id": doc.name,
					"input_type": doc.input_type,
					"source_title": (doc.get("title") or "").strip() or extracted.title or doc.file_name,
					"chunk_index": c.chunk_index,
					"text": c.text,
					"char_start": c.char_start,
					"char_end": c.char_end,
					"metadata": chunk_metadata(extracted.metadata, c.char_start, c.char_end),
				}
			)
		return out

	def test_empty_pipeline_matches_legacy(self):
		from huf.ai.knowledge import indexer
		from huf.ai.knowledge.extractors import ExtractedText

		extracted = ExtractedText(text=self.TEXT, title="Doc", metadata={"page_offsets": [[0, 1], [1300, 2]], "k": "v"})
		source = types.SimpleNamespace(chunk_size=200, chunk_overlap=20, pipeline_stages=[])

		class D(dict):
			name = "KI-1"
			input_type = "Text"
			file_name = "f.txt"

		doc = D()
		with patch.object(indexer, "_extract_text", return_value=extracted):
			pdoc, h = indexer._run_ingestion_pipeline(doc, source)
		self.assertEqual(indexer._build_chunk_data(doc, pdoc), self._legacy(indexer, doc, source, extracted))
		self.assertEqual(pdoc.character_count, extracted.character_count)
		self.assertTrue(h)

	def test_noop_stage_same_chunks_new_hash(self):
		from huf.ai.knowledge import indexer
		from huf.ai.knowledge.extractors import ExtractedText

		extracted = ExtractedText(text=self.TEXT, title="Doc", metadata=None)
		src0 = types.SimpleNamespace(chunk_size=200, chunk_overlap=20, pipeline_stages=[])
		src1 = types.SimpleNamespace(chunk_size=200, chunk_overlap=20, pipeline_stages=[row("noop", "preprocess")])

		class D(dict):
			name = "KI-1"
			input_type = "Text"
			file_name = "f"

		doc = D()
		with patch.object(indexer, "_extract_text", return_value=extracted):
			p0, h0 = indexer._run_ingestion_pipeline(doc, src0)
			p1, h1 = indexer._run_ingestion_pipeline(doc, src1)
		self.assertEqual(indexer._build_chunk_data(doc, p0), indexer._build_chunk_data(doc, p1))
		self.assertNotEqual(h0, h1)
