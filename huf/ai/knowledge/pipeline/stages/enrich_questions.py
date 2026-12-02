"""``enrich_questions``: optional question-generation enrichment (opt-in, LLM cost).

For each chunk the stage asks an LLM for up to ``questions_per_chunk`` questions
the passage answers and appends them as extra index entries with
``metadata.kind="question"``. The generated question text is only used for
embedding/matching. At retrieval time a question hit is replaced by its source
chunk text (``metadata.parent_text``) via :func:`question_hit_to_parent`, so
generated text never reaches the model as evidence.

Opt-in: the stage only runs when a Knowledge Source pipeline row enables it.
Cost is bounded by ``max_chunks`` (chunks enriched per document).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from ..base import PipelineChunk, Stage

QUESTION_KIND = "question"
MAX_QUESTION_CHARS = 300
MAX_PASSAGE_CHARS = 4000
MAX_QUESTIONS_PER_CHUNK = 10

QUESTION_SCHEMA = {
	"type": "object",
	"properties": {"questions": {"type": "array", "items": {"type": "string"}}},
	"required": ["questions"],
	"additionalProperties": False,
}


def sanitize_questions(raw: Any, limit: int) -> list[str]:
	"""Keep at most ``limit`` distinct, non-empty, length-capped question strings."""
	if not isinstance(raw, list):
		return []
	out: list[str] = []
	seen: set[str] = set()
	for item in raw:
		if not isinstance(item, str):
			continue
		text = re.sub(r"\s+", " ", item).strip()[:MAX_QUESTION_CHARS]
		key = text.lower()
		if not text or key in seen:
			continue
		seen.add(key)
		out.append(text)
		if len(out) >= limit:
			break
	return out


def generate_questions(passage: str, *, count: int, provider: str, model: str) -> list[str]:
	"""Ask the LLM for questions about ``passage``. Any failure yields ``[]``."""
	from huf.ai.providers.structured_output import complete_structured_json

	messages = [
		{
			"role": "system",
			"content": (
				f"Write up to {count} short questions that the passage below answers. "
				'Return JSON: {"questions": [...]}. Use only the passage; do not answer.'
			),
		},
		{"role": "user", "content": passage[:MAX_PASSAGE_CHARS]},
	]
	res = complete_structured_json(
		model=model,
		provider=provider,
		messages=messages,
		response_format={
			"type": "json_schema",
			"json_schema": {"name": "chunk_questions", "schema": QUESTION_SCHEMA, "strict": True},
		},
		temperature=0,
		max_tokens=400,
	)
	if not res.get("ok"):
		return []
	try:
		payload = json.loads(res.get("response") or "{}")
	except (TypeError, ValueError):
		return []
	return sanitize_questions(payload.get("questions") if isinstance(payload, dict) else None, count)


def is_question_hit(metadata: dict | None) -> bool:
	return bool(metadata) and metadata.get("kind") == QUESTION_KIND


def question_hit_to_parent(item: dict) -> dict | None:
	"""Replace a question hit's text with its source chunk text.

	Returns ``None`` when the hit has no parent text (it is dropped rather than
	exposing generated text). Non-question items are returned unchanged.
	"""
	meta = item.get("metadata") or {}
	if not is_question_hit(meta):
		return item
	parent_text = meta.get("parent_text")
	if not isinstance(parent_text, str) or not parent_text.strip():
		return None
	cleaned = {k: v for k, v in meta.items() if k not in ("kind", "parent_text")}
	return {**item, "text": parent_text, "metadata": {**cleaned, "enriched_by": QUESTION_KIND}}


def _text_key(text: str) -> str:
	norm = re.sub(r"\s+", " ", (text or "").strip().lower())
	return hashlib.sha256(norm.encode()).hexdigest()


def collapse_question_hits(items: list[dict]) -> list[dict]:
	"""Map question hits to parent text and merge them into the matching real hit.

	Real (non-question) hits are never merged with each other, so unrelated rows
	with identical text keep their own entries. A question hit is merged into a
	row with the same text (max score) or, failing that, kept as its parent text.
	"""
	if not any(is_question_hit(i.get("metadata")) for i in items):
		return items
	entries: list[tuple[dict, bool]] = []
	real_idx: dict[str, int] = {}
	for item in items:
		mapped = question_hit_to_parent(item)
		if mapped is None:
			continue
		is_q = mapped is not item
		if not is_q:
			real_idx.setdefault(_text_key(mapped["text"]), len(entries))
		entries.append((mapped, is_q))
	merged: dict[int, dict] = {}
	q_idx: dict[str, int] = {}
	drop: set[int] = set()
	for i, (mapped, is_q) in enumerate(entries):
		if not is_q:
			continue
		key = _text_key(mapped["text"])
		target = real_idx.get(key)
		if target is None:
			target = q_idx.setdefault(key, i)
		if target == i:
			continue
		drop.add(i)
		base = merged.get(target, entries[target][0])
		if (mapped.get("score") or 0) > (base.get("score") or 0):
			merged[target] = {**base, "score": mapped["score"], "norm_score": mapped.get("norm_score")}
	return [merged.get(i, e[0]) for i, e in enumerate(entries) if i not in drop]


class EnrichQuestionsStage(Stage):
	name = "enrich_questions"
	phase = "enrich"
	version = "1"
	config_schema = {  # noqa: RUF012
		"provider": {"type": "string", "default": ""},
		"model": {"type": "string", "default": ""},
		"questions_per_chunk": {"type": "integer", "default": 3},
		"max_chunks": {"type": "integer", "default": 200},
	}

	def apply(self, doc, ctx, config):
		provider, model = config["provider"].strip(), config["model"].strip()
		if not provider or not model:
			raise ValueError("enrich_questions requires provider and model")  # noqa: TRY003
		per_chunk = config["questions_per_chunk"]
		if not 1 <= per_chunk <= MAX_QUESTIONS_PER_CHUNK:
			raise ValueError(f"questions_per_chunk must be between 1 and {MAX_QUESTIONS_PER_CHUNK}")  # noqa: TRY003
		if config["max_chunks"] < 1:
			raise ValueError("max_chunks must be at least 1")  # noqa: TRY003

		targets = [c for c in doc.chunks if c.text and c.text.strip()]
		capped = len(targets) > config["max_chunks"]
		targets = targets[: config["max_chunks"]]
		next_index = max((c.chunk_index for c in doc.chunks), default=-1) + 1

		added, failed = 0, 0
		for chunk in targets:
			questions = generate_questions(chunk.text, count=per_chunk, provider=provider, model=model)
			if not questions:
				failed += 1
				continue
			for question in questions:
				doc.chunks.append(
					PipelineChunk(
						text=question,
						chunk_index=next_index,
						char_start=chunk.char_start,
						char_end=chunk.char_end,
						metadata={
							"kind": QUESTION_KIND,
							"parent_chunk_index": chunk.chunk_index,
							"parent_text": chunk.text,
						},
					)
				)
				next_index += 1
				added += 1

		doc.trace.append(
			{
				"stage": self.name,
				"questions": added,
				"chunks_enriched": len(targets) - failed,
				"chunks_failed": failed,
				"capped": capped,
			}
		)
