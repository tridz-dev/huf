"""Library list model: per-source health, summary counts, sort and filter. Pure functions."""

HEALTH_ORDER = ["broken", "attention", "updating", "ready", "empty", "paused"]
SORTS = ("attention", "name", "recent")
IN_PROGRESS_SOURCE = ("Indexing", "Rebuilding")


def fold_counts(rows) -> dict:
	"""Fold ``{status, count}`` rows into total/indexed/pending/failed. Skipped inputs are counted apart and never in ``total``."""
	c = {"total": 0, "indexed": 0, "pending": 0, "failed": 0, "skipped": 0}
	for r in rows:
		status, n = r.get("status"), int(r.get("count") or 0)
		if status == "Skipped":
			c["skipped"] += n
			continue
		c["total"] += n
		if status == "Indexed":
			c["indexed"] += n
		elif status in ("Pending", "Processing"):
			c["pending"] += n
		elif status == "Error":
			c["failed"] += n
	return c


def evaluate_health(disabled, status, counts) -> str:
	"""Mirror of evaluateHealth in frontend/src/components/agent/knowledge/sourceHealth.ts."""
	if disabled:
		return "paused"
	if status == "Error" and counts["failed"] == 0:
		# A source error that no document explains. Failed documents alone are "attention":
		# search still runs over the documents that are ready.
		return "broken"
	if counts["pending"] > 0 or status in IN_PROGRESS_SOURCE:
		return "updating"
	if counts["total"] == 0:
		return "empty"
	if counts["failed"] > 0:
		return "attention"
	return "ready" if counts["indexed"] > 0 else "empty"


def summarize(rows) -> dict:
	"""Counts per health over ``rows`` (each has a ``health`` key)."""
	summary = {"total": len(rows), **dict.fromkeys(HEALTH_ORDER, 0)}
	for r in rows:
		summary[r["health"]] += 1
	return summary


def sort_rows(rows, sort: str):
	if sort == "name":
		return sorted(rows, key=lambda r: (r["source_name"] or r["name"]).lower())
	if sort == "recent":
		return sorted(rows, key=lambda r: str(r.get("modified") or ""), reverse=True)
	by_recent = sorted(rows, key=lambda r: str(r.get("modified") or ""), reverse=True)
	return sorted(by_recent, key=lambda r: HEALTH_ORDER.index(r["health"]))
