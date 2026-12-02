"""Fair ranking of retrieved chunks across sources with different score scales.

Backends score on incompatible scales (keyword BM25 ~3, cosine ~0.4, hybrid RRF ~0.03), so
sorting by raw score lets one source crowd out the rest. With more than one contributing
source we rank by reciprocal-rank fusion over each source's own order; the raw ``score`` on
every row is left untouched. ``min_score`` is applied on the native score before this step.
With a single contributing source the plain raw-score order is kept.
"""

RRF_K = 60


def _raw(row) -> float:
	return row.get("score") or 0


def merge_rank(rows: list[dict], source_order: list[str] | None = None) -> list[dict]:
	"""Return ``rows`` ordered for the final top-N (all rows, not truncated)."""
	by_source: dict[str, list[dict]] = {}
	for row in rows:
		by_source.setdefault(row["source"], []).append(row)
	for group in by_source.values():
		group.sort(key=_raw, reverse=True)
	if len(by_source) <= 1:
		return [r for g in by_source.values() for r in g]

	order = {name: i for i, name in enumerate(source_order or [])}
	fused = []
	for name, group in by_source.items():
		for rank, row in enumerate(group):
			fused.append((-1 / (RRF_K + rank + 1), order.get(name, len(order)), rank, row))
	fused.sort(key=lambda t: t[:3])
	return [t[3] for t in fused]
