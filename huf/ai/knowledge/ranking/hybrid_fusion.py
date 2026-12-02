"""Vector-first fusion for the sqlite hybrid backend (lane L3b, HYBRID-EVAL).

Measured on 36 docs / 48 queries with gemini-embedding-001: weighted rank fusion of a BM25 leg
costs 9 of 24 paraphrase top-1s (22 -> 13), because OR-of-terms BM25 over a small corpus lets one
everyday word ("courier", "keep") beat the semantic winner. The keyword leg therefore only
participates when the question carries an identifier-shaped token (digit-bearing code, ALLCAPS
acronym, hyphenated code) or a quoted phrase, which is where vectors are weakest. Otherwise the
result is exactly the vector order.
"""

import re

VECTOR_RRF_WEIGHT = 2.0
KEYWORD_RRF_WEIGHT = 1.0
RRF_K = 60

_ID_TOKEN = re.compile(r"^(?=.*\d)[\w-]{2,}$|^[A-Z]{2,}[A-Z0-9-]*$")
_DIGIT_CODE = re.compile(r"^(?=.*\d)[\w-]{2,}$")
_QUOTED = re.compile(r'"[^"]+"')


def keyword_gate_open(query: str | None) -> bool:
	"""True when the question contains an identifier-shaped token or a quoted phrase."""
	if not query:
		return False
	if _QUOTED.search(query):
		return True
	# A fully SHOUTED question has no ALLCAPS signal: only digit-bearing codes count then.
	pattern = _ID_TOKEN if any(c.islower() for c in query) else _DIGIT_CODE
	return any(pattern.match(tok) for tok in re.findall(r"[\w-]+", query))


def fuse_rows(vector_ids: list, keyword_ids: list, use_keyword: bool) -> list:
	"""Order row ids. Inputs are best-first. Without the gate this is the vector order unchanged."""
	if not use_keyword or not keyword_ids:
		return list(vector_ids)
	scores: dict = {}
	for ids, weight in ((vector_ids, VECTOR_RRF_WEIGHT), (keyword_ids, KEYWORD_RRF_WEIGHT)):
		for rank, rid in enumerate(ids, start=1):
			scores[rid] = scores.get(rid, 0.0) + weight / (RRF_K + rank)
	position = {rid: i for i, rid in enumerate(vector_ids)}
	# Ties (same fused score) fall back to the vector order, then keyword-only rows.
	return sorted(scores, key=lambda r: (-scores[r], position.get(r, len(position))))


def similarity_from_distance(distance: float | None) -> float:
	"""Same 0..1 scale as the sqlite_vec and faiss backends, so min-score means the same thing."""
	# Unknown distance (no vector row) must not read as a perfect match and slip past min-score.
	if distance is None:
		return 0.0
	return 1.0 / (1.0 + float(distance))
