"""Built-in chunkers: ``sentence`` (flat) and ``hierarchical`` (parent-child)."""

from __future__ import annotations

from typing import Any

from .base import Chunker, ChunkerOutput, ChunkRecord


class SentenceChunker(Chunker):
	def chunk(self, text: str, **options: Any) -> ChunkerOutput:
		from .sentence import chunk_text

		chunks = chunk_text(
			text=text,
			chunk_size=int(options.get("chunk_size") or 512),
			chunk_overlap=int(options.get("chunk_overlap") if options.get("chunk_overlap") is not None else 50),
		)
		return ChunkerOutput(
			chunks=[ChunkRecord(c.text, c.chunk_index, c.char_start, c.char_end) for c in chunks]
		)


class HierarchicalChunker(Chunker):
	def chunk(self, text: str, **options: Any) -> ChunkerOutput:
		from .hierarchical import DEFAULT_CHILD_SIZE, DEFAULT_PARENT_SIZE, build_hierarchy

		h = build_hierarchy(
			text,
			parent_size=options.get("parent_size") or DEFAULT_PARENT_SIZE,
			child_size=options.get("child_size") or DEFAULT_CHILD_SIZE,
			child_overlap=options.get("child_overlap") or 0,
			scope=options.get("scope") or "",
		)
		return ChunkerOutput(
			chunks=[
				ChunkRecord(
					c.text, c.chunk_index, c.char_start, c.char_end,
					{"parent_id": c.parent_id, "parent_index": c.parent_index},
				)
				for c in h.children
			],
			parents=h.parents,
		)  # fmt: skip
