"""Built-in preprocessing stage pack: pure fixtures, idempotency, determinism, runner integration."""

import unittest

from huf.ai.knowledge.pipeline.base import PipelineChunk, PipelineDoc, StageContext, validate_config
from huf.ai.knowledge.pipeline.registry import get_registry
from huf.ai.knowledge.pipeline.runner import resolve_stages, run_pipeline
from huf.ai.knowledge.pipeline.stages import pii_mask
from huf.ai.knowledge.pipeline.stages.dedupe_chunks import DedupeChunksStage
from huf.ai.knowledge.pipeline.stages.doc_type import DocTypeStage, classify
from huf.ai.knowledge.pipeline.stages.language_detect import LanguageDetectStage, heuristic_language
from huf.ai.knowledge.pipeline.stages.normalize_whitespace import NormalizeWhitespaceStage
from huf.ai.knowledge.pipeline.stages.pii_mask import PiiMaskStage
from huf.ai.knowledge.pipeline.stages.strip_headers_footers import StripHeadersFootersStage
from huf.ai.knowledge.pipeline.stages.table_to_markdown import TableToMarkdownStage

CTX = StageContext()
NAMES = [
	"strip_headers_footers", "normalize_whitespace", "pii_mask", "language_detect",
	"doc_type", "dedupe_chunks", "table_to_markdown",
]


def run(stage, doc, **kw):
	stage().apply(doc, CTX, validate_config(stage.config_schema, kw))
	return doc


def paged(pages):
	text, offsets, pos = "", [], 0
	for i, p in enumerate(pages):
		offsets.append([pos, i + 1])
		text += p
		pos += len(p)
	return PipelineDoc(text=text, metadata={"page_offsets": offsets}, character_count=len(text))


def page_of(doc, needle):
	idx = doc.text.index(needle)
	return [pg for st, pg in doc.metadata["page_offsets"] if st <= idx][-1]


class TestRegistry(unittest.TestCase):
	def test_all_registered_with_schema_and_valid_phase(self):
		reg = get_registry()
		for name in NAMES:
			self.assertIn(name, reg)
			self.assertEqual(reg[name].name, name)
			self.assertIsInstance(reg[name].config_schema, dict)
			validate_config(reg[name].config_schema, {})  # defaults are valid

	def test_resolve_stages_phase_check(self):
		with self.assertRaises(ValueError):
			resolve_stages([{"stage": "pii_mask", "phase": "enrich"}])


class TestHeadersFooters(unittest.TestCase):
	WORDS = ["apple", "river", "stone", "cloud", "ember"]
	PAGES = [
		f"ACME Corp Confidential\nfirst {w} line\nmiddle {w} line\nlast {w} line\nPage {i}\n\n"
		for i, w in enumerate(WORDS, 1)
	]

	def test_strips_repeating_and_keeps_offsets(self):
		doc = run(StripHeadersFootersStage, paged(self.PAGES))
		self.assertNotIn("ACME", doc.text)
		self.assertNotIn("Page 3\n", doc.text)
		self.assertIn("cloud", doc.text)
		self.assertEqual(page_of(doc, "cloud"), 4)
		self.assertEqual(len(doc.metadata["page_offsets"]), 5)

	def test_idempotent(self):
		once = run(StripHeadersFootersStage, paged(self.PAGES))
		twice = run(StripHeadersFootersStage, PipelineDoc(text=once.text, metadata=dict(once.metadata)))
		self.assertEqual(once.text, twice.text)

	def test_below_min_pages_and_no_offsets_noop(self):
		doc = run(StripHeadersFootersStage, paged(self.PAGES[:2]))
		self.assertIn("ACME", doc.text)
		plain = run(StripHeadersFootersStage, PipelineDoc(text="ACME\nx\n" * 5))
		self.assertIn("ACME", plain.text)

	def test_unique_edges_survive(self):
		pages = [f"Title {i}\nbody {i}\nend {i}\n" for i in "abcde"]
		doc = run(StripHeadersFootersStage, paged(pages))
		self.assertIn("Title a", doc.text)

	def test_warn_mode_does_not_change_text(self):
		original = paged(self.PAGES).text
		doc = run(StripHeadersFootersStage, paged(self.PAGES), mode="warn")
		self.assertEqual(doc.text, original)
		self.assertGreater(doc.trace[-1]["lines_would_remove"], 0)


class TestNormalizeWhitespace(unittest.TestCase):
	def test_normalizes(self):
		doc = run(NormalizeWhitespaceStage, PipelineDoc(text="a  b  c \t d  \r\n\n\n\n\nz\u200b"))
		self.assertEqual(doc.text, "a b c d\n\nz")

	def test_idempotent_and_offsets(self):
		doc = paged(["a   b\n\n\n\nc\n", "d    e\n"])
		run(NormalizeWhitespaceStage, doc)
		self.assertEqual(doc.text, "a b\n\nc\nd e\n")
		self.assertEqual(doc.metadata["page_offsets"], [[0, 1], [7, 2]])
		again = run(NormalizeWhitespaceStage, PipelineDoc(text=doc.text))
		self.assertEqual(again.text, doc.text)

	def test_keep_tabs_and_empty(self):
		self.assertEqual(run(NormalizeWhitespaceStage, PipelineDoc(text="a\tb"), keep_tabs=True).text, "a\tb")
		self.assertIsNone(run(NormalizeWhitespaceStage, PipelineDoc(text=None)).text)


class TestPiiMask(unittest.TestCase):
	TEXT = (
		"Mail jane.doe+x@example.co.uk or call +1 415-555-0132. Card 4111 1111 1111 1111. "
		"IBAN GB82 WEST 1234 5698 7654 32. SSN 123-45-6789. Aadhaar 2345 6789 0123. PAN ABCDE1234F."
	)

	def test_no_leaks_for_covered_patterns(self):
		out, counts = pii_mask.mask_text(self.TEXT)
		for raw in ("jane.doe", "415-555-0132", "4111", "WEST 1234", "123-45-6789", "2345 6789", "ABCDE1234F"):
			self.assertNotIn(raw, out)
		self.assertEqual(
			counts, {"email": 1, "iban": 1, "card": 1, "ssn": 1, "aadhaar": 1, "pan": 1, "phone": 1}
		)

	def test_luhn_and_iban_negatives(self):
		for s in ("Order 4111 1111 1111 1112 shipped", "IBAN GB82 WEST 1234 5698 7654 33"):
			out, _ = pii_mask.mask_text(s, ("card", "iban"))
			self.assertEqual(out, s)
		self.assertTrue(pii_mask.luhn_ok("4111111111111111"))
		self.assertFalse(pii_mask.luhn_ok("1234"))

	def test_dates_versions_and_short_numbers_untouched(self):
		s = "On 2024-05-06 v1.2.3 shipped 12 items, ref 1234 and 5-10 items."
		self.assertEqual(pii_mask.mask_text(s)[0], s)

	def test_modes(self):
		self.assertEqual(pii_mask.mask_text("a@b.com", ("email",), "drop")[0], "")
		h1 = pii_mask.mask_text("a@b.com", ("email",), "hash")[0]
		self.assertEqual(h1, pii_mask.mask_text("a@b.com", ("email",), "hash")[0])
		self.assertRegex(h1, r"^\[EMAIL:[0-9a-f]{8}\]$")
		self.assertNotEqual(h1, pii_mask.mask_text("c@b.com", ("email",), "hash")[0])

	def test_idempotent(self):
		for mode in ("mask", "hash", "drop"):
			once, _ = pii_mask.mask_text(self.TEXT, mode=mode)
			self.assertEqual(pii_mask.mask_text(once, mode=mode)[0], once)

	def test_stage_masks_title_keeps_offsets_and_trace_has_counts_only(self):
		doc = paged(["Contact a@b.com now\n", "Second page\n"])
		doc.title = "x@y.org notes"
		run(PiiMaskStage, doc)
		self.assertNotIn("@", doc.text + doc.title)
		self.assertEqual(page_of(doc, "Second"), 2)
		self.assertEqual(doc.trace[-1], {"stage": "pii_mask", "masked": {"email": 1}})

	def test_types_subset_and_unknown_type(self):
		doc = run(PiiMaskStage, PipelineDoc(text="a@b.com 123-45-6789"), types=["email"])
		self.assertIn("123-45-6789", doc.text)
		with self.assertRaises(ValueError):
			run(PiiMaskStage, PipelineDoc(text="x"), types=["bogus"])


class TestPiiPhonePrefix(unittest.TestCase):
	def test_international_phone_fully_masked(self):
		out, counts = pii_mask.mask_text("call +91 98765 43210 now", ("phone",))
		self.assertEqual(out, "call [PHONE] now")
		self.assertEqual(counts, {"phone": 1})


class TestLanguageAndDocType(unittest.TestCase):
	def test_heuristic(self):
		self.assertEqual(heuristic_language("the cat is on the mat and the dog is in the house"), "en")
		self.assertEqual(heuristic_language("el gato está en la casa y el perro en el jardín de la abuela"), "es")
		self.assertEqual(heuristic_language("12345 ???"), "und")

	def test_stage_writes_language_and_respects_existing(self):
		doc = run(LanguageDetectStage, PipelineDoc(text="the cat is on the mat and the dog is in the house"))
		self.assertIn(doc.metadata["language"], ("en",))
		keep = PipelineDoc(text="the cat is on the mat", metadata={"language": "xx"})
		self.assertEqual(run(LanguageDetectStage, keep).metadata["language"], "xx")
		self.assertEqual(run(LanguageDetectStage, keep, overwrite=True).metadata["language"], "en")

	def test_classify(self):
		self.assertEqual(classify("Invoice_2024.pdf", "pdf"), "invoice")
		self.assertEqual(classify("data.xlsx", "xlsx"), "spreadsheet")
		self.assertEqual(classify("Employee Handbook.docx", None), "manual")
		self.assertEqual(classify("blob.bin", None), "other")
		self.assertEqual(classify(None, "csv"), "spreadsheet")

	def test_doc_type_stage(self):
		doc = run(DocTypeStage, PipelineDoc(title="notes.txt", metadata={}))
		self.assertEqual(doc.metadata["doc_type"], "text")
		doc = run(DocTypeStage, PipelineDoc(title="zzz", metadata={}), default="misc")
		self.assertEqual(doc.metadata["doc_type"], "misc")


class TestDedupe(unittest.TestCase):
	def _doc(self):
		texts = ["Alpha  text", "beta", "alpha text", "gamma", "BETA"]
		return PipelineDoc(chunks=[PipelineChunk(t, i, i * 10, i * 10 + 5) for i, t in enumerate(texts)])

	def test_drop_keeps_first_and_renumbers(self):
		doc = run(DedupeChunksStage, self._doc())
		self.assertEqual([c.text for c in doc.chunks], ["Alpha  text", "beta", "gamma"])
		self.assertEqual([c.chunk_index for c in doc.chunks], [0, 1, 2])
		self.assertEqual(doc.trace[-1]["duplicates"], 2)

	def test_stable_across_reruns_and_idempotent(self):
		a = [c.text for c in run(DedupeChunksStage, self._doc()).chunks]
		b = [c.text for c in run(DedupeChunksStage, self._doc()).chunks]
		self.assertEqual(a, b)
		again = run(DedupeChunksStage, PipelineDoc(chunks=[PipelineChunk(t, i, 0, 1) for i, t in enumerate(a)]))
		self.assertEqual([c.text for c in again.chunks], a)

	def test_mark_mode(self):
		doc = run(DedupeChunksStage, self._doc(), mode="mark")
		self.assertEqual(len(doc.chunks), 5)
		self.assertEqual(doc.chunks[2].metadata["duplicate_of"], 0)
		self.assertEqual(doc.chunks[4].metadata["duplicate_of"], 1)
		self.assertNotIn("duplicate_of", doc.chunks[0].metadata)

	def test_no_chunks(self):
		self.assertEqual(run(DedupeChunksStage, PipelineDoc()).chunks, [])


class TestTableToMarkdown(unittest.TestCase):
	def test_xlsx(self):
		doc = PipelineDoc(text="## Sheet: S\nname\tqty\napple\t3\npi|pe\t4\n\nnote", metadata={"file_type": "xlsx"})
		run(TableToMarkdownStage, doc)
		self.assertEqual(
			doc.text,
			"## Sheet: S\n| name | qty |\n| --- | --- |\n| apple | 3 |\n| pi\\|pe | 4 |\n\nnote",
		)
		before = doc.text
		run(TableToMarkdownStage, doc)
		self.assertEqual(doc.text, before)

	def test_csv_records(self):
		doc = PipelineDoc(text="a: 1\nb: 2\n\na: 3\nb: 4", metadata={"file_type": "csv"})
		run(TableToMarkdownStage, doc)
		self.assertEqual(doc.text, "| a | b |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |")

	def test_csv_non_record_text_and_other_types_untouched(self):
		for text, ft in (("just prose here", "csv"), ("a\tb\nc\td", "pdf"), ("a: 1\n\na: 2", None)):
			doc = PipelineDoc(text=text, metadata={"file_type": ft} if ft else {})
			run(TableToMarkdownStage, doc)
			self.assertEqual(doc.text, text)


class TestRunnerIntegration(unittest.TestCase):
	def test_full_pack_through_runner_deterministic(self):
		rows = [
			{"idx": 1, "stage": "normalize_whitespace"},
			{"idx": 2, "stage": "pii_mask"},
			{"idx": 3, "stage": "language_detect"},
			{"idx": 4, "stage": "doc_type"},
			{"idx": 5, "stage": "dedupe_chunks"},
		]
		def go():
			specs = resolve_stages(rows)
			def extract(p):
				p.text = "Mail  me@x.com\n\n\n\nthe cat is on the mat and the dog is in the house"
				p.title = "faq.txt"
				p.metadata = {}
			def chunk(p):
				for i, t in enumerate(p.text.split("\n\n")):
					p.chunks.append(PipelineChunk(t, i, 0, len(t)))
				p.chunks.append(PipelineChunk(p.chunks[0].text, 2, 0, 1))
			return run_pipeline(specs, CTX, extract, chunk)
		a, b = go(), go()
		self.assertEqual(a.text, b.text)
		self.assertNotIn("me@x.com", a.text)
		self.assertEqual(len(a.chunks), 2)
		self.assertEqual((a.metadata["doc_type"], a.metadata["language"]), ("faq", "en"))
		self.assertTrue(all(t["status"] == "ok" for t in a.trace if "status" in t))
