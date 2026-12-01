"""Whitelisted read API for the Knowledge library list (server-side filter, sort and honest counts)."""

import frappe
from frappe import _

from huf.ai.knowledge.library.reasons import friendly_reason
from huf.ai.knowledge.library.health import (
	SORTS,
	HEALTH_ORDER,
	evaluate_health,
	fold_counts,
	sort_rows,
	summarize,
)

MAX_PAGE_SIZE = 100
SOURCE_FIELDS = [
	"name",
	"source_name",
	"description",
	"knowledge_type",
	"scope",
	"status",
	"error_message",
	"total_chunks",
	"disabled",
	"modified",
	"creation",
]


def _failure_reasons(failing: set[str]) -> dict[str, str]:
	"""Most recent failed document's plain reason per source."""
	if not failing:
		return {}
	rows = frappe.get_list(
		"Knowledge Input",
		filters={"status": "Error", "knowledge_source": ["in", list(failing)]},
		fields=["knowledge_source", "error_message"],
		order_by="modified desc",
		limit_page_length=2000,
	)
	out: dict[str, str] = {}
	for r in rows:
		out.setdefault(r["knowledge_source"], friendly_reason(r.get("error_message")))
	return out


def _reason(row: dict, reasons: dict[str, str]) -> str:
	counts = row["counts"]
	if row["health"] == "broken":
		return friendly_reason(row.get("error_message"), source=True)
	if row["health"] == "attention":
		n = counts["failed"]
		first = reasons.get(row["name"], "")
		head = f"{n} {'document' if n == 1 else 'documents'} could not be read."
		return f"{head} {first}".strip()
	if row["health"] == "updating":
		return f"Indexing {counts['indexed']:,} of {counts['total']:,} documents. You can still search what is ready."
	return ""


@frappe.whitelist()
def get_library(search: str = "", health: str = "all", sort: str = "attention", start: int = 0, limit: int = 20):
	"""Sources with health, plus summary counts for the (search-filtered) whole library.

	``summary`` ignores the ``health`` filter on purpose so the chips stay honest.
	"""
	if not frappe.has_permission("Knowledge Source", "read"):
		frappe.throw(_("Not permitted to read knowledge sources"), frappe.PermissionError)
	if sort not in SORTS:
		sort = "attention"
	if health != "all" and health not in HEALTH_ORDER:
		frappe.throw(_("Unknown status filter"))
	start = max(int(start or 0), 0)
	limit = min(max(int(limit or 20), 1), MAX_PAGE_SIZE)

	filters = {"source_name": ["like", f"%{search.strip()}%"]} if search and search.strip() else {}
	sources = frappe.get_list("Knowledge Source", filters=filters, fields=SOURCE_FIELDS, limit_page_length=0)
	count_rows = frappe.get_list(
		"Knowledge Input",
		fields=["knowledge_source", "status", {"COUNT": "name", "as": "count"}],
		group_by="knowledge_source, status",
		limit_page_length=0,
	)
	grouped: dict[str, list] = {}
	for r in count_rows:
		grouped.setdefault(r["knowledge_source"], []).append(r)

	rows = []
	for s in sources:
		counts = fold_counts(grouped.get(s["name"], []))
		rows.append({**s, "counts": counts, "health": evaluate_health(s.get("disabled"), s.get("status"), counts)})

	summary = summarize(rows)
	matching = rows if health == "all" else [r for r in rows if r["health"] == health]
	page = sort_rows(matching, sort)[start : start + limit]
	reasons = _failure_reasons({r["name"] for r in page if r["health"] == "attention"})
	for r in page:
		r["reason"] = _reason(r, reasons)
		r.pop("error_message", None)  # raw text stays server-side
	return {
		"items": page,
		"total": len(matching),
		"has_more": start + limit < len(matching),
		"summary": summary,
	}
