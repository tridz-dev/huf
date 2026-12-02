"""What a backend's ``score`` means, so the playground can show it honestly.

Scores are never rescaled; this only describes them. Suggested minimums come from the WF2
real-embedding runs (13-doc corpus, gemini-embedding-001): the value that kept every relevant
passage and dropped most irrelevant ones. They are shown as suggestions, never applied silently.
"""

_COSINE = {"kind": "cosine", "label": "Cosine similarity, higher is closer", "max": 1.0, "step": 0.05}
_INV_L2 = {"kind": "distance_inverse", "label": "1 / (1 + L2 distance), 0 to 1, not cosine", "max": 1.0, "step": 0.05}

SCORE_SCALES = {
	"sqlite_fts": {"kind": "bm25", "label": "BM25 keyword relevance, open-ended", "max": None, "step": 0.5},
	"sqlite_hybrid": {"kind": "rank_fusion", "label": "Rank fusion score, about 0.01 to 0.05", "max": 0.05, "step": 0.005},
	"sqlite_vec": {**_INV_L2, "suggested_min": 0.53},
	"faiss": {**_INV_L2, "suggested_min": 0.55},
	"chroma": {**_COSINE, "suggested_min": 0.45},
	"pgvector": _COSINE,
	"pinecone": _COSINE,
	"zvec": _COSINE,
	"weaviate": _COSINE,
	"redis": _COSINE,
}
_INNER = {"kind": "inner_product", "label": "Inner product, higher is closer, not bounded to 1", "max": None, "step": 0.05}
UNKNOWN_SCALE = {"kind": "unknown", "label": "Backend specific score", "max": None, "step": 0.05}


def score_scale(knowledge_type: str | None, metric: str | None = None) -> dict:
	"""``metric`` is the backend's configured distance metric; zvec scores follow it
	(cosine -> 1 - d, l2 -> 1 / (1 + d), ip -> raw inner product)."""
	if knowledge_type == "zvec":
		base = {"l2": _INV_L2, "ip": _INNER}.get((metric or "cosine").lower(), _COSINE)
		return {"suggested_min": None, **base}
	return {"suggested_min": None, **SCORE_SCALES.get(knowledge_type or "", UNKNOWN_SCALE)}


DEFAULT_MISS_BELOW = 0.5


def miss_below(knowledge_type: str | None) -> float | None:
	"""Top score under which a search counts as a miss for this backend; None when the scale
	(BM25, rank fusion, unknown) has no absolute meaning, so only empty results are misses."""
	scale = score_scale(knowledge_type)
	if scale["kind"] not in ("cosine", "distance_inverse"):
		return None
	return scale["suggested_min"] or DEFAULT_MISS_BELOW
