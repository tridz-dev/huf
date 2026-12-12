"""Whitelisted read API for the Knowledge library list (server-side filter, sort and honest counts)."""

import frappe
from frappe import _

from huf.ai.knowledge.library.health import (
	HEALTH_ORDER,
	SORTS,
	evaluate_health,
	fold_counts,
	sort_rows,
	summarize,
)
from huf.ai.knowledge.library.reasons import friendly_reason, is_page_item, item_reason, unreadable_summary

MAX_PAGE_SIZE = 100
MAX_SOURCES = 5000
LIGHT_FIELDS = ["name", "source_name", "status", "disabled", "modified", "error_message"]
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


def _like_escape(term: str) -> str:
	"""Escape LIKE wildcards so a search for "100%" or "a_b" matches literally."""
	return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _failure_reasons(failing: set[str]) -> dict[str, tuple[str, bool]]:
	"""Most recent failed document's plain reason per source, and whether every failed item is a web page."""
	if not failing:
		return {}
	rows = frappe.get_list(
		"Knowledge Input",
		filters={"status": "Error", "knowledge_source": ["in", list(failing)]},
		fields=["knowledge_source", "error_message", "url", "file_name"],
		order_by="modified desc",
		limit_page_length=2000,
	)
	out: dict[str, tuple[str, bool]] = {}
	for r in rows:
		page = is_page_item(r.get("url"), r.get("file_name"))
		reason, pages = out.get(r["knowledge_source"], (item_reason(r.get("error_message"), r.get("url"), r.get("file_name")), True))
		out[r["knowledge_source"]] = (reason, pages and page)
	return out


def _reason(row: dict, reasons: dict[str, tuple[str, bool]]) -> str:
	counts = row["counts"]
	if row["health"] == "broken":
		return friendly_reason(row.get("error_message"), source=True)
	if row["health"] == "attention":
		n = counts["failed"]
		first, pages = reasons.get(row["name"], ("", False))
		return unreadable_summary(n, first, pages)
	if row["health"] == "updating":
		return f"Indexing {counts['indexed']:,} of {counts['total']:,} documents. You can still search what is ready."
	return ""


@frappe.whitelist()
def get_library(
	search: str = "", health: str = "all", sort: str = "attention", start: int = 0, limit: int = 20
):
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

	filters = (
		{"source_name": ["like", f"%{_like_escape(search.strip())}%"]} if search and search.strip() else {}
	)
	# Lightweight pass over every matching source: enough to compute health and the summary.
	light = frappe.get_list(
		"Knowledge Source", filters=filters, fields=LIGHT_FIELDS, limit_page_length=MAX_SOURCES
	)
	names = [s["name"] for s in light]
	grouped: dict[str, list] = {}
	if names:
		# One row per (source, status), restricted to the sources found above.
		count_rows = frappe.get_list(
			"Knowledge Input",
			filters={"knowledge_source": ["in", names]},
			fields=["knowledge_source", "status", {"COUNT": "name", "as": "count"}],
			group_by="knowledge_source, status",
			limit_page_length=MAX_SOURCES * 8,
		)
		for r in count_rows:
			grouped.setdefault(r["knowledge_source"], []).append(r)

	rows = []
	for s in light:
		counts = fold_counts(grouped.get(s["name"], []))
		rows.append(
			{**s, "counts": counts, "health": evaluate_health(s.get("disabled"), s.get("status"), counts)}
		)

	summary = summarize(rows)
	matching = rows if health == "all" else [r for r in rows if r["health"] == health]
	page = sort_rows(matching, sort)[start : start + limit]
	# Heavy columns (description etc.) are fetched for the visible page only.
	full = (
		{
			r["name"]: r
			for r in frappe.get_list(
				"Knowledge Source",
				filters={"name": ["in", [r["name"] for r in page]]},
				fields=SOURCE_FIELDS,
				limit_page_length=limit,
			)
		}
		if page
		else {}
	)
	page = [{**full.get(r["name"], {}), **r} for r in page]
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
