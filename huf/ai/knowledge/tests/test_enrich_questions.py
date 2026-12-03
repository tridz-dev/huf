"""enrich_questions (T02-PR20): stage behaviour and question-hit substitution. Pure, no bench."""

import unittest
from unittest.mock import patch

from huf.ai.knowledge.pipeline.base import PipelineChunk, PipelineDoc, StageContext, validate_config
from huf.ai.knowledge.pipeline.registry import get_registry
from huf.ai.knowledge.pipeline.stages import enrich_questions as eq
from huf.ai.knowledge.pipeline.stages.enrich_questions import (
	EnrichQuestionsStage,
	collapse_question_hits,
	question_hit_to_parent,
	sanitize_questions,
)

CTX = StageContext()
GOOD = {"provider": "openai", "model": "gpt-4o-mini"}


def _doc(*texts):
	chunks = [
		PipelineChunk(text=t, chunk_index=i, char_start=0, char_end=len(t)) for i, t in enumerate(texts)
	]
	return PipelineDoc(text=" ".join(texts), chunks=chunks)


def _run(doc, **kw):
	cfg = validate_config(EnrichQuestionsStage.config_schema, {**GOOD, **kw})
	EnrichQuestionsStage().apply(doc, CTX, cfg)
	return doc


def _hit(text, score, kind=None, **meta):
	metadata = {**({"kind": kind} if kind else {}), **meta}
	return {"text": text, "score": score, "metadata": metadata, "source": "S", "title": "T"}


class TestSanitize(unittest.TestCase):
	def test_strips_dedupes_caps_and_drops_junk(self):
		raw = ["  What is X?  ", "what is x?", "", "   ", 7, None, "Why Y?"]
		self.assertEqual(sanitize_questions(raw, 5), ["What is X?", "Why Y?"])

	def test_respects_limit(self):
		self.assertEqual(sanitize_questions(["a?", "b?", "c?"], 2), ["a?", "b?"])

	def test_non_list_and_length_cap(self):
		self.assertEqual(sanitize_questions("nope", 3), [])
		long = "q" * 1000
		self.assertEqual(len(sanitize_questions([long], 1)[0]), eq.MAX_QUESTION_CHARS)


class TestStage(unittest.TestCase):
	def test_registered_and_defaults_off_in_registry(self):
		self.assertIs(get_registry()["enrich_questions"], EnrichQuestionsStage)
		self.assertEqual(EnrichQuestionsStage.phase, "enrich")

	def test_appends_question_chunks_with_parent_text(self):
		doc = _doc("alpha passage", "beta passage")
		with patch.object(eq, "generate_questions", side_effect=lambda t, **k: [f"Q about {t.split()[0]}?"]):
			_run(doc, questions_per_chunk=1)
		added = doc.chunks[2:]
		self.assertEqual([c.text for c in added], ["Q about alpha?", "Q about beta?"])
		self.assertEqual([c.chunk_index for c in doc.chunks], [0, 1, 2, 3])
		self.assertEqual(added[0].metadata["kind"], "question")
		self.assertEqual(added[0].metadata["parent_chunk_index"], 0)
		self.assertEqual(added[0].metadata["parent_text"], "alpha passage")
		self.assertEqual(doc.trace[-1]["questions"], 2)
		self.assertFalse(doc.trace[-1]["capped"])

	def test_original_chunks_are_untouched(self):
		doc = _doc("one", "two")
		with patch.object(eq, "generate_questions", return_value=["Q?"]):
			_run(doc)
		self.assertEqual([c.text for c in doc.chunks[:2]], ["one", "two"])
		self.assertNotIn("kind", doc.chunks[0].metadata)

	def test_max_chunks_caps_cost_and_traces_it(self):
		doc = _doc("a", "b", "c")
		with patch.object(eq, "generate_questions", return_value=["Q?"]) as gen:
			_run(doc, max_chunks=2)
		self.assertEqual(gen.call_count, 2)
		self.assertTrue(doc.trace[-1]["capped"])

	def test_failed_generation_is_counted_not_raised(self):
		doc = _doc("a", "b")
		with patch.object(eq, "generate_questions", side_effect=[[], ["Q?"]]):
			_run(doc)
		self.assertEqual(doc.trace[-1]["chunks_failed"], 1)
		self.assertEqual(doc.trace[-1]["questions"], 1)

	def test_blank_chunks_are_skipped(self):
		doc = _doc("   ", "real")
		with patch.object(eq, "generate_questions", return_value=["Q?"]) as gen:
			_run(doc)
		gen.assert_called_once()
		self.assertEqual(gen.call_args.args[0], "real")

	def test_missing_provider_or_model_rejected(self):
		with self.assertRaises(ValueError):
			_run(_doc("a"), provider="", model="m")
		with self.assertRaises(ValueError):
			_run(_doc("a"), provider="p", model="  ")

	def test_question_count_bounds(self):
		with self.assertRaises(ValueError):
			_run(_doc("a"), questions_per_chunk=0)
		with self.assertRaises(ValueError):
			_run(_doc("a"), questions_per_chunk=eq.MAX_QUESTIONS_PER_CHUNK + 1)

	def test_max_chunks_must_be_positive(self):
		with self.assertRaises(ValueError):
			_run(_doc("a"), max_chunks=0)

	def test_unknown_config_key_rejected(self):
		with self.assertRaises(ValueError):
			validate_config(EnrichQuestionsStage.config_schema, {**GOOD, "rerank": True})

	def test_generate_questions_failure_returns_empty(self):
		with patch("huf.ai.providers.structured_output.complete_structured_json", return_value={"ok": False}):
			self.assertEqual(eq.generate_questions("text", count=2, provider="p", model="m"), [])

	def test_generate_questions_parses_structured_response(self):
		resp = {"ok": True, "response": '{"questions": ["What?", "What?", "Why?"]}'}
		with patch("huf.ai.providers.structured_output.complete_structured_json", return_value=resp) as m:
			out = eq.generate_questions("text", count=5, provider="p", model="m")
		self.assertEqual(out, ["What?", "Why?"])
		self.assertEqual(m.call_args.kwargs["provider"], "p")

	def test_generate_questions_bad_json_returns_empty(self):
		with patch(
			"huf.ai.providers.structured_output.complete_structured_json",
			return_value={"ok": True, "response": "{not json"},
		):
			self.assertEqual(eq.generate_questions("text", count=2, provider="p", model="m"), [])


class TestQuestionHitSubstitution(unittest.TestCase):
	def test_question_hit_replaced_by_parent_text_and_question_text_gone(self):
		item = _hit(
			"Generated question?", 0.9, kind="question", parent_text="Real chunk.", parent_chunk_index=3
		)
		out = question_hit_to_parent(item)
		self.assertEqual(out["text"], "Real chunk.")
		self.assertNotIn("Generated question?", repr(out))
		self.assertNotIn("kind", out["metadata"])
		self.assertNotIn("parent_text", out["metadata"])
		self.assertEqual(out["metadata"]["enriched_by"], "question")

	def test_question_hit_without_parent_text_is_dropped(self):
		self.assertIsNone(question_hit_to_parent(_hit("Q?", 0.9, kind="question")))
		self.assertIsNone(question_hit_to_parent(_hit("Q?", 0.9, kind="question", parent_text="  ")))

	def test_plain_hit_unchanged(self):
		item = _hit("plain", 0.4)
		self.assertIs(question_hit_to_parent(item), item)

	def test_question_and_real_chunk_collapse_to_one_row_with_max_score(self):
		real = _hit("Real chunk.", 0.6)
		q = _hit("Q?", 0.9, kind="question", parent_text="Real chunk.")
		out = collapse_question_hits([real, q])
		self.assertEqual(len(out), 1)
		self.assertEqual(out[0]["text"], "Real chunk.")
		self.assertEqual(out[0]["score"], 0.9)

	def test_dedupe_is_whitespace_and_case_insensitive(self):
		out = collapse_question_hits(
			[_hit("A  B", 0.2), _hit("q1", 0.8, kind="question", parent_text="a b"), _hit("other", 0.1)]
		)
		self.assertEqual([r["text"] for r in out], ["A  B", "other"])

	def test_collapse_keeps_distinct_real_rows_in_order(self):
		out = collapse_question_hits([_hit("first", 0.1), _hit("second", 0.9), _hit("first", 0.5)])
		# real (non-question) rows are never merged with each other
		self.assertEqual([r["text"] for r in out], ["first", "second", "first"])

	def test_no_question_text_survives_collapse(self):
		items = [
			_hit("Q one?", 0.9, kind="question", parent_text="Chunk one."),
			_hit("Q orphan?", 0.8, kind="question"),
			_hit("Chunk two.", 0.5),
		]
		out = collapse_question_hits(items)
		self.assertNotIn("Q one?", repr(out))
		self.assertNotIn("Q orphan?", repr(out))
		self.assertEqual([r["text"] for r in out], ["Chunk one.", "Chunk two."])
