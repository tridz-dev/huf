"""Shared helpers for preprocess stages: offset-preserving text transforms.

Pure module. A document's ``metadata["page_offsets"]`` (``[[char_start, page]]``)
must stay valid when a stage rewrites the text, so transforms run per page
segment and the offsets are rebuilt from the new segment lengths.
"""

from __future__ import annotations

from collections.abc import Callable


def split_segments(text: str, page_offsets) -> list[tuple[int | None, str]]:
	"""Split ``text`` at page starts into ``(page_no, segment)`` pairs.

	Without usable offsets the whole text is one ``(None, text)`` segment.
	"""
	text = text or ""
	if not page_offsets:
		return [(None, text)]
	pairs = sorted((int(o[0]), int(o[1])) for o in page_offsets)
	segments = []
	if pairs[0][0] > 0:
		segments.append((None, text[: pairs[0][0]]))
	for i, (start, page) in enumerate(pairs):
		end = pairs[i + 1][0] if i + 1 < len(pairs) else len(text)
		segments.append((page, text[start:end]))
	return segments


def join_segments(segments: list[tuple[int | None, str]]) -> tuple[str, list[list[int]] | None]:
	"""Join segments and recompute ``page_offsets`` (None when no page info)."""
	parts, offsets, pos = [], [], 0
	for page, seg in segments:
		if page is not None:
			offsets.append([pos, page])
		parts.append(seg)
		pos += len(seg)
	return "".join(parts), (offsets or None)


def rewrite_doc_text(doc, fn: Callable[[str, int | None], str]) -> None:
	"""Apply ``fn(segment, page)`` to every page segment and fix offsets."""
	offsets = (doc.metadata or {}).get("page_offsets")
	segments = [(p, fn(s, p)) for p, s in split_segments(doc.text, offsets)]
	text, new_offsets = join_segments(segments)
	doc.text = text
	doc.character_count = len(text)
	if offsets is not None:
		doc.metadata = {**doc.metadata, "page_offsets": new_offsets or []}
