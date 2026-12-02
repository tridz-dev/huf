"""Fair ranking of retrieved chunks across sources with different score scales.

Backends score on incompatible scales (keyword BM25 ~3, cosine ~0.4, hybrid RRF ~0.03), so
sorting by raw score lets one source crowd out the rest. With more than one contributing
source we rank by reciprocal-rank fusion over each source's own order; the raw ``score`` on
every row is left untouched. ``min_score`` is applied on the native score before this step.
With a single contributing source the plain raw-score order is kept.
"""

from .dedup import dedup_across_sources

RRF_K = 60
RRF_MAX = 2 / (RRF_K + 1)  # best possible hybrid score: rank 1 in both lists
BM25_HALF = 5.0  # a BM25 score of 5 reads as "0.5 strong"

# Tie-break only: rank-1 rows of every source tie under RRF, so the source whose own score says it
# is more convincing goes first. Heuristic scale by score_kind, else guessed from magnitude.


def quality(score, kind=None) -> float:
	"""Map a native score onto roughly 0..1 for tie-breaking between sources (never shown or stored)."""
	s = max(0.0, float(score or 0))
	if kind is None:
		kind = "bm25" if s > 1 else "rank_fusion" if s < 0.05 else "cosine"
	if kind == "rank_fusion":
		return min(1.0, s / RRF_MAX)
	if kind == "bm25":
		return s / (s + BM25_HALF)
	return min(1.0, s)


def _raw(row) -> float:
	return row.get("score") or 0


def merge_rank(rows: list[dict], source_order: list[str] | None = None, score_kinds: dict | None = None) -> list[dict]:
	"""Return ``rows`` ordered for the final top-N (all rows, not truncated).

	Multi-source: RRF, ties broken by the row's own normalised quality, then source order; the same
	passage from several sources is collapsed (``also_in`` lists the others).
	"""
	by_source: dict[str, list[dict]] = {}
	for row in rows:
		by_source.setdefault(row["source"], []).append(row)
	for group in by_source.values():
		# A backend that ranks by something other than its displayed score (sqlite_hybrid: fused order,
		# similarity score) tags rows with "backend_rank"; keep that order instead of re-sorting.
		if group and all("backend_rank" in r for r in group):
			group.sort(key=lambda r: r["backend_rank"])
		else:
			group.sort(key=_raw, reverse=True)
	if len(by_source) <= 1:
		return [r for g in by_source.values() for r in g]

	order = {name: i for i, name in enumerate(source_order or [])}
	fused = []
	for name, group in by_source.items():
		for rank, row in enumerate(group):
			q = quality(row.get("score"), (score_kinds or {}).get(name) or row.get("score_kind"))
			fused.append((-1 / (RRF_K + rank + 1), -q, order.get(name, len(order)), rank, row))
	fused.sort(key=lambda t: t[:4])
	return dedup_across_sources([t[4] for t in fused])
