"""Parent-child (hierarchical) chunking.

Splits text into larger parents and, inside each parent, smaller children that
carry the parent linkage. Built on LlamaIndex's ``HierarchicalNodeParser`` (a
sentence splitter per level) so both levels respect sentence boundaries. Parent
ids stay deterministic (hash of scope/position/text) so reprocessing the same
input yields the same parent ids; LlamaIndex node ids are never persisted.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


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

	from llama_index.core import Document
	from llama_index.core.node_parser import HierarchicalNodeParser, SentenceSplitter, get_root_nodes

	from huf.ai.knowledge.nltk_env import ensure_writable_nltk_data

	ensure_writable_nltk_data()

	parser = HierarchicalNodeParser.from_defaults(
		node_parser_ids=["parent", "child"],
		node_parser_map={
			"parent": SentenceSplitter(chunk_size=parent_size, chunk_overlap=0),
			"child": SentenceSplitter(chunk_size=child_size, chunk_overlap=child_overlap),
		},
	)
	nodes = parser.get_nodes_from_documents([Document(text=text)])
	roots = get_root_nodes(nodes)
	children_by_parent: dict[str, list] = {}
	for node in nodes:
		parent_ref = node.parent_node
		if parent_ref is not None:
			children_by_parent.setdefault(parent_ref.node_id, []).append(node)

	child_index = 0
	for p_idx, parent in enumerate(roots):
		p_start = max(0, parent.start_char_idx or 0)
		p_end = max(p_start, min(parent.end_char_idx or p_start + len(parent.text), len(text)))
		parent_text = parent.text
		pid = make_parent_id(scope, p_idx, p_start, p_end, parent_text)
		out.parents.append(ParentChunk(pid, p_idx, parent_text, p_start, p_end))

		kids = children_by_parent.get(parent.node_id) or [parent]
		search_from = 0
		for kid in kids:
			if kid is parent:
				rel_start = 0
			else:
				# LlamaIndex child offsets are relative to the parent text; locate
				# defensively so a version change cannot corrupt absolute offsets.
				rel_start = parent_text.find(kid.text, search_from)
				if rel_start < 0:
					rel_start = min(max(0, kid.start_char_idx or 0), max(0, len(parent_text) - 1))
			search_from = max(search_from, rel_start + 1)
			c_start = p_start + rel_start
			c_end = min(c_start + len(kid.text), p_end) if p_end > p_start else c_start + len(kid.text)
			out.children.append(ChildChunk(kid.text, child_index, c_start, max(c_end, c_start), pid, p_idx))
			child_index += 1
	return out
