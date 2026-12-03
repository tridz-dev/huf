"""``dedupe_chunks``: remove (or mark) chunks whose content repeats in a document.

Content hash over whitespace/case-normalised text; first occurrence is kept.
``drop`` removes later copies and renumbers ``chunk_index`` contiguously;
``mark`` keeps them with ``metadata.duplicate_of`` (index of the first copy).
Scope is the document being processed (the stage contract sees one input).
"""

from __future__ import annotations

import hashlib
import re

from ..base import Stage

MODES = ("drop", "mark")


def content_hash(text: str) -> str:
	norm = re.sub(r"\s+", " ", (text or "").strip().lower())
	return hashlib.sha256(norm.encode()).hexdigest()


class DedupeChunksStage(Stage):
	name = "dedupe_chunks"
	phase = "enrich"
	version = "1"
	config_schema = {"mode": {"type": "string", "default": "drop", "enum": list(MODES)}}

	def apply(self, doc, ctx, config):
		seen: dict[str, int] = {}
		kept, dupes = [], 0
		for chunk in doc.chunks:
			h = content_hash(chunk.text)
			if h in seen:
				dupes += 1
				if config["mode"] == "mark":
					chunk.metadata = {**chunk.metadata, "duplicate_of": seen[h]}
					kept.append(chunk)
				continue
			seen[h] = chunk.chunk_index
			kept.append(chunk)
		if config["mode"] == "drop" and dupes:
			for i, chunk in enumerate(kept):
				chunk.chunk_index = i
		doc.chunks = kept
		doc.trace.append({"stage": self.name, "duplicates": dupes})
