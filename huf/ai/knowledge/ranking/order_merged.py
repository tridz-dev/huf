"""Order per-source search hits into one best-first list."""

from typing import Any

from ..scoring import order_results
from .score_merge import merge_rank


def order_merged(per_source: dict[str, list[dict[str, Any]]], sources: list[str], limit: int) -> list[dict[str, Any]]:
	"""Merge per-source hits into one best-first list of at most ``limit`` rows.

	Comparable scores (one source, one shared score kind, or a ``norm_score`` on every
	row) use ``order_results``; otherwise sources on incompatible scales are fused by
	reciprocal rank (``merge_rank``) so no source crowds out the rest.
	"""
	flat = [r for rows in per_source.values() for r in rows]
	if len(per_source) <= 1 and flat and all("backend_rank" in r for r in flat):
		# A backend may rank by something other than its displayed score (sqlite_hybrid's fused
		# order); a single source keeps the backend's own order.
		return merge_rank(flat, sources)[:limit]
	kinds = {r.get("score_kind") or "unknown" for r in flat}
	comparable = (
		len(per_source) <= 1
		or (len(kinds) == 1 and "unknown" not in kinds)
		or all(r.get("norm_score") is not None for r in flat)
	)
	if comparable:
		return order_results(per_source, limit)
	return merge_rank(flat, sources)[:limit]
