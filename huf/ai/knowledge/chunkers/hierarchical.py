"""Parent-child (hierarchical) chunking.

Pure module: splits text into larger parents and, inside each parent, smaller
children that carry the parent linkage. Reuses the sentence chunker so both
levels respect sentence boundaries. Ids are deterministic so reprocessing the
same input yields the same parent ids.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .sentence import chunk_text

DEFAULT_PARENT_SIZE = 2048
DEFAULT_CHILD_SIZE = 512
MAX_PARENT_TEXT_CHARS = 100_000  # text size guard for the stored parent


@dataclass
class ParentChunk:
	parent_id: str
	parent_index: int
	text: str
	char_start: int
	char_end: int


@dataclass
class ChildChunk:
	text: str
	chunk_index: int
	char_start: int
	char_end: int
	parent_id: str
	parent_index: int


@dataclass
class Hierarchy:
	parents: list[ParentChunk] = field(default_factory=list)
	children: list[ChildChunk] = field(default_factory=list)


def make_parent_id(scope: str, parent_index: int, char_start: int, char_end: int, text: str) -> str:
	"""Deterministic parent id (hash) for the same scope/position/text."""
	blob = f"{scope}\x1f{parent_index}\x1f{char_start}\x1f{char_end}\x1f{text}"
	return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def build_hierarchy(
	text: str,
	parent_size: int = DEFAULT_PARENT_SIZE,
	child_size: int = DEFAULT_CHILD_SIZE,
	child_overlap: int = 0,
	scope: str = "",
) -> Hierarchy:
	"""Split ``text`` into parents (~parent_size) and children (~child_size).

	Child offsets are absolute (relative to ``text``). ``scope`` (usually the
	Knowledge Input name) is folded into the parent id.
	"""
	parent_size = int(parent_size or DEFAULT_PARENT_SIZE)
	child_size = int(child_size or DEFAULT_CHILD_SIZE)
	if child_size >= parent_size:
		raise ValueError("child_size must be smaller than parent_size")
	child_overlap = max(0, min(int(child_overlap or 0), child_size - 1))

	out = Hierarchy()
	if not text or not text.strip():
		return out

	child_index = 0
	for p_idx, parent in enumerate(chunk_text(text, chunk_size=parent_size, chunk_overlap=0)):
		p_start = max(0, parent.char_start)
		p_end = max(p_start, min(parent.char_end, len(text)))
		parent_text = parent.text
		pid = make_parent_id(scope, p_idx, p_start, p_end, parent_text)
		out.parents.append(ParentChunk(pid, p_idx, parent_text, p_start, p_end))

		for child in chunk_text(parent_text, chunk_size=child_size, chunk_overlap=child_overlap):
			c_start = p_start + child.char_start
			c_end = min(p_start + child.char_end, p_end) if p_end > p_start else c_start + len(child.text)
			out.children.append(ChildChunk(child.text, child_index, c_start, max(c_end, c_start), pid, p_idx))
			child_index += 1
	return out
