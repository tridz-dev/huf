"""Chunker contract shared by every registered chunker."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChunkRecord:
	"""One indexable chunk. ``metadata`` carries e.g. ``parent_id``/``parent_index``."""

	text: str
	chunk_index: int
	char_start: int
	char_end: int
	metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ChunkerOutput:
	chunks: list[ChunkRecord] = field(default_factory=list)
	# ParentChunk-shaped objects (hierarchical chunkers); empty for flat chunkers.
	parents: list[Any] = field(default_factory=list)


class Chunker(ABC):
	"""Splits text into chunks. Subclasses are instantiated with no arguments."""

	@abstractmethod
	def chunk(self, text: str, **options: Any) -> ChunkerOutput:
		"""Chunk ``text``. Options: ``chunk_size``, ``chunk_overlap``, ``parent_size``,
		``child_size``, ``scope``. Chunkers ignore options they do not use."""
