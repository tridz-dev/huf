"""Embedding usage + dimension bookkeeping, kept out of embedding.py (wiring only there)."""

from typing import Any

import frappe


def record_response(response: Any, model: str) -> None:
	"""Accumulate tokens, list-price cost (when known) and the vector size of one embedding call."""
	try:
		data = getattr(response, "data", None) or []
		if data:
			frappe.local.huf_embed_dim = len(data[0]["embedding"])
		usage = getattr(response, "usage", None)
		tokens = int(getattr(usage, "total_tokens", 0) or getattr(usage, "prompt_tokens", 0) or 0)
		if not tokens:
			return
		cost = 0.0
		try:
			import litellm

			p, c = litellm.cost_per_token(model=model, prompt_tokens=tokens, completion_tokens=0)
			cost = float(p or 0) + float(c or 0)
		except Exception:
			pass  # no price data: tokens are still useful
		acc = getattr(frappe.local, "huf_embed_usage", None) or {"tokens": 0, "cost": 0.0}
		acc["tokens"] += tokens
		acc["cost"] += cost
		frappe.local.huf_embed_usage = acc
	except Exception:
		pass


def pop_usage() -> dict[str, float]:
	"""Return and reset the usage accumulated since the last call."""
	acc = getattr(frappe.local, "huf_embed_usage", None) or {"tokens": 0, "cost": 0.0}
	frappe.local.huf_embed_usage = {"tokens": 0, "cost": 0.0}
	return acc


def last_dimension() -> int | None:
	return getattr(frappe.local, "huf_embed_dim", None)


_DIM_HINTS = ("dimension", "expects", "vector size", "shape", "size mismatch", "assertionerror")


def stored_error(exc: BaseException, expected: int | None) -> str:
	"""Message stored on the input/source. Dimension mismatches from ANY backend become one plain
	sentence (FAISS raises a bare AssertionError, sqlite_vec a dimension text)."""
	text = str(exc)
	hit = isinstance(exc, AssertionError) or any(h in text.lower() for h in _DIM_HINTS)
	actual = last_dimension()
	if hit and expected and actual and int(actual) != int(expected):
		return (
			f"The embedding size ({int(actual)}) does not match this source ({int(expected)}). "
			"Change the dimension in Settings and rebuild."
		)
	from huf.ai.knowledge.ingestion.stored_reason import plain_reason

	return plain_reason(exc)
