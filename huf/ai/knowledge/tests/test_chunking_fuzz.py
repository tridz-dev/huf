# Track-Item: det-edge-hunt
"""Seeded edge/fuzz tests for the sentence chunker (no bench, no network, no LLM).

Invariants: never raises on sane options, no empty chunks, deterministic, chunk text is
drawn from the source, indices are consecutive.  The LlamaIndex splitter is exercised when
installed; the dependency-free fallback ``_simple_chunk`` is always exercised.
"""

import random
import subprocess
import sys
import textwrap
import unittest

from huf.ai.knowledge.chunkers.builtin import SentenceChunker
from huf.ai.knowledge.chunkers.sentence import _simple_chunk, chunk_text

try:
	import llama_index.core  # noqa: F401

	HAVE_LLAMA = True
except ImportError:
	HAVE_LLAMA = False

if HAVE_LLAMA:
	try:  # the splitter needs NLTK punkt data; hosts where it is unreadable skip those tests
		chunk_text("Probe sentence number one. " * 40, 32, 4)
	except Exception:
		HAVE_LLAMA = False

SEED = 4321
EDGE_TEXTS = {
	"empty": "",
	"spaces": "   \n\t  ",
	"one_char": "a",
	"crlf": "Line one.\r\nLine two.\r\n" * 50,
	"nul": "abc\x00def. " * 80,
	"emoji": "Hello \U0001f600 world. " * 120,
	"rtl": "مرحبا بالعالم. " * 120,
	"combining": ("é" * 30 + ". ") * 60,
	"no_boundaries": "x" * 5000,
	"long_words": ("supercalifragilistic" * 10 + " ") * 40,
}


def _rand_text(rng, n):
	alphabet = list("abcdefg  .\n!?\U0001f600é‮")
	return "".join(rng.choice(alphabet) for _ in range(n))


def _check_invariants(tc, chunks, text, label=""):
	for i, c in enumerate(chunks):
		tc.assertTrue(c.text.strip(), f"{label}: empty chunk {i}")
		tc.assertEqual(c.chunk_index, i, label)
		tc.assertGreaterEqual(c.char_end, c.char_start, label)


class TestSimpleFallback(unittest.TestCase):
	def test_edge_texts(self):
		for name, text in EDGE_TEXTS.items():
			for size, overlap in ((512, 50), (64, 0), (64, 32), (1, 0), (2, 1)):
				chunks = _simple_chunk(text, size, overlap)
				_check_invariants(self, chunks, text, f"{name} {size}/{overlap}")
				self.assertEqual([c.text for c in chunks], [c.text for c in _simple_chunk(text, size, overlap)])
				if not text.strip():
					self.assertEqual(chunks, [])

	def test_chunks_are_substrings_and_cover_first_chunk(self):
		text = "First sentence here. Second sentence follows. Third one ends. " * 40
		chunks = _simple_chunk(text, 100, 10)
		self.assertTrue(chunks[0].text and text.startswith(chunks[0].text))
		for c in chunks:
			self.assertIn(c.text, text)
			self.assertLessEqual(len(c.text), 100)

	def test_ten_megabyte_single_line_terminates_and_bounds_chunks(self):
		text = "y" * (10 * 1024 * 1024)
		chunks = _simple_chunk(text, 4096, 50)
		self.assertTrue(all(len(c.text) <= 4096 for c in chunks))
		self.assertGreaterEqual(len(chunks), 10 * 1024 * 1024 // 4096)

	def test_seeded_random_text(self):
		rng = random.Random(SEED)
		for _ in range(150):
			text = _rand_text(rng, rng.randint(0, 3000))
			size = rng.randint(2, 400)
			overlap = rng.randint(0, size // 2)
			chunks = _simple_chunk(text, size, overlap)
			_check_invariants(self, chunks, text, f"size={size} overlap={overlap}")
			self.assertTrue(all(len(c.text) <= size for c in chunks))
			self.assertEqual(chunks, _simple_chunk(text, size, overlap))

	def test_degenerate_overlap_keeps_all_text(self):
		text = "Line one. " * 50
		for size, overlap in ((10, 10), (10, 50), (0, 0), (64, 63)):
			chunks = _simple_chunk(text, size, overlap)
			self.assertEqual(chunks[-1].char_end, len(text), (size, overlap))
			covered = set()
			for c in chunks:
				covered.update(range(c.char_start, c.char_end))
			self.assertTrue(all(i in covered or text[i].isspace() for i in range(len(text))), (size, overlap))

	def test_degenerate_overlap_terminates(self):
		code = textwrap.dedent(
			"""
			from huf.ai.knowledge.chunkers.sentence import _simple_chunk
			for size, overlap in ((10, 10), (10, 50), (0, 0), (64, 63)):
				_simple_chunk('Line one.\\r\\n' * 50, size, overlap)
			"""
		)
		subprocess.run([sys.executable, "-c", code], timeout=10, check=True, capture_output=True)


@unittest.skipUnless(HAVE_LLAMA, "llama_index or its NLTK data not available")
class TestLlamaSplitter(unittest.TestCase):
	def test_edge_texts_never_raise_and_have_no_empty_chunks(self):
		for name, text in EDGE_TEXTS.items():
			chunks = chunk_text(text, 128, 16)
			if text == "":
				# llama SentenceSplitter returns one empty chunk for "" (the indexer skips empty text earlier)
				self.assertIn([c.text for c in chunks], ([], [""]), name)
				continue
			_check_invariants(self, chunks, text, name)
			self.assertEqual([c.text for c in chunks], [c.text for c in chunk_text(text, 128, 16)], name)
			if not text.strip():
				self.assertEqual(chunks, [], name)

	def test_nonsense_overlap_is_a_clear_error_not_a_hang(self):
		with self.assertRaises(ValueError):
			chunk_text("hello world. " * 50, 10, 50)

	def test_seeded_random_text_property(self):
		rng = random.Random(SEED)
		for _ in range(25):
			text = _rand_text(rng, rng.randint(1, 2000))
			chunks = chunk_text(text, 64, 8)
			_check_invariants(self, chunks, text)

	def test_large_single_line_is_split(self):
		chunks = chunk_text("word " * 40_000, 256, 20)
		self.assertGreater(len(chunks), 10)

	def test_sentence_chunker_option_defaults(self):
		out = SentenceChunker().chunk("A sentence. " * 100, chunk_size=0, chunk_overlap=None)
		self.assertGreaterEqual(len(out.chunks), 1)  # size 0/None falls back to 512, overlap None to 50
		self.assertIn([c.text for c in SentenceChunker().chunk("").chunks], ([], [""]))


if __name__ == "__main__":
	unittest.main()
