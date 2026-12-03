"""``strip_headers_footers``: drop lines that repeat on most pages.

Needs ``metadata.page_offsets`` (PDF / OCR); without page info it is a no-op.
Digits are normalised so "Page 3" and "Page 4" count as the same line. Default
thresholds are conservative; ``warn`` mode only records how many lines would be
removed (counts only, never the text).
"""

from __future__ import annotations

import re
from collections import Counter

from ..base import Stage
from ._segments import rewrite_doc_text, split_segments

MODES = ("strip", "warn")


def _key(line: str) -> str:
	return re.sub(r"\d+", "#", re.sub(r"\s+", " ", line.strip().lower()))


def _edge_indexes(lines: list[str], edge_lines: int) -> list[int]:
	nonblank = [i for i, ln in enumerate(lines) if ln.strip()]
	picked = nonblank[:edge_lines] + nonblank[-edge_lines:]
	return sorted(set(picked))


def find_repeating(pages: list[str], edge_lines: int, min_fraction: float, min_pages: int) -> set[str]:
	"""Normalised line keys appearing at page edges on > ``min_fraction`` of pages."""
	if len(pages) < min_pages:
		return set()
	counts: Counter = Counter()
	for page in pages:
		lines = page.split("\n")
		counts.update({_key(lines[i]) for i in _edge_indexes(lines, edge_lines) if _key(lines[i])})
	return {k for k, n in counts.items() if n / len(pages) > min_fraction}


def strip_page(page: str, repeating: set[str], edge_lines: int) -> tuple[str, int]:
	lines = page.split("\n")
	drop = {i for i in _edge_indexes(lines, edge_lines) if _key(lines[i]) in repeating}
	if not drop:
		return page, 0
	return "\n".join(ln for i, ln in enumerate(lines) if i not in drop), len(drop)


class StripHeadersFootersStage(Stage):
	name = "strip_headers_footers"
	phase = "preprocess"
	version = "1"
	config_schema = {
		"mode": {"type": "string", "default": "strip", "enum": list(MODES)},
		"edge_lines": {"type": "integer", "default": 2},
		"min_fraction": {"type": "number", "default": 0.6},
		"min_pages": {"type": "integer", "default": 3},
	}

	def apply(self, doc, ctx, config):
		offsets = (doc.metadata or {}).get("page_offsets")
		if not doc.text or not offsets:
			return
		segments = [s for p, s in split_segments(doc.text, offsets) if p is not None]
		repeating = find_repeating(
			segments, config["edge_lines"], config["min_fraction"], config["min_pages"]
		)
		if not repeating:
			doc.trace.append({"stage": self.name, "lines_removed": 0})
			return
		removed = [0]

		def fn(seg, page):
			if page is None:
				return seg
			new, n = strip_page(seg, repeating, config["edge_lines"])
			removed[0] += n
			return new if config["mode"] == "strip" else seg

		rewrite_doc_text(doc, fn)
		key = "lines_removed" if config["mode"] == "strip" else "lines_would_remove"
		doc.trace.append({"stage": self.name, key: removed[0]})
