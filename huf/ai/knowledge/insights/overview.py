"""Knowledge > Overview endpoints: health, ingestion queue, retrieval quality, usage, missed queries.

Read endpoints are permission-scoped (frappe.get_list applies the caller's rules).
Anything a backend or contract cannot supply is returned as
``{"available": False, "reason": ...}`` so the UI says so instead of showing 0.
"""

import json
import re
import statistics
from collections import defaultdict
from datetime import timedelta
from typing import Any, Dict, List  # noqa: UP035

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, get_datetime, getdate

from huf.ai.knowledge.api.safe_input import parse_list_arg
from huf.ai.knowledge.insights.retrieval_log import group_key
from huf.ai.knowledge.library.reasons import friendly_reason, is_page_item, item_reason, unreadable_summary
from huf.ai.knowledge.ranking.score_scale import miss_below

LOW_SCORE = 0.5
MAX_LOG_ROWS = 50000
MAX_MISSED = 5
MAX_NEVER_CITED = 5
MAX_CITATION_RUNS = 5000
_CITE_RE = re.compile(r"\[(\d{1,3})\](?!\()")
QUEUE_LIMIT = 20
RETRYABLE = "Error"

LOG_FIELDS = [
	"creation",
	"knowledge_source",
	"agent",
	"run_id",
	"query_hash",
	"query_text",
	"result_count",
	"top_score",
	"latency_ms",
]


def one_line(text, limit: int = 160) -> str:
	"""Collapse a multi-line error to one readable reason line."""
	flat = " ".join(str(text or "").replace("*", " ").split())
	return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def unavailable(reason: str) -> dict[str, Any]:
	return {"available": False, "reason": reason}


def clamp_days(days) -> int:
	try:
		return max(1, min(int(days), 90))
	except (TypeError, ValueError):
		return 7


# ---- health ----------------------------------------------------------------


def compute_health(sources: list[dict[str, Any]], failed_inputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
	"""Count sources by state and list the ones that need a fix, with one reason line each."""
	counts = {"sources": len(sources), "working": 0, "not_working": 0, "indexing": 0, "paused": 0}
	problems = []
	for s in sources:
		name = s["name"]
		label = s.get("source_name") or name
		if s.get("disabled"):
			counts["paused"] += 1
		elif s["status"] == "Error" and not failed_inputs.get(name):
			counts["not_working"] += 1
			problems.append(
				{
					"source": name,
					"label": label,
					"pill": "Not working",
					"reason": friendly_reason(s.get("error_message"), source=True),
				}
			)
		elif s["status"] in ("Pending", "Indexing", "Rebuilding"):
			counts["indexing"] += 1
		else:
			bad = failed_inputs.get(name)
			if not bad:
				counts["working"] += 1
			else:
				counts["not_working"] += 1
				problems.append(
					{
						"source": name,
						"label": label,
						"pill": "Needs attention",
						"reason": unreadable_summary(bad["count"], friendly_reason(bad["error"]), bad.get("pages", False)),
					}
				)
	return {**counts, "problems": problems}


def _health() -> dict[str, Any]:
	sources = frappe.get_list(
		"Knowledge Source",
		fields=["name", "source_name", "status", "disabled", "error_message"],
		limit_page_length=0,
	)
	failed: dict[str, dict[str, Any]] = {}
	for r in frappe.get_list(
		"Knowledge Input",
		filters={"status": "Error"},
		fields=["knowledge_source", "error_message", "url", "file_name"],
		order_by="modified desc",
		limit_page_length=2000,
	):
		slot = failed.setdefault(r["knowledge_source"], {"count": 0, "error": r["error_message"], "pages": True})
		slot["count"] += 1
		slot["pages"] = slot["pages"] and is_page_item(r.get("url"), r.get("file_name"))
	return compute_health(sources, failed)


# ---- ingestion -------------------------------------------------------------


def _ingestion() -> dict[str, Any]:
	rows = frappe.get_list(
		"Knowledge Input",
		filters={"status": ["in", ["Pending", "Processing", "Error"]]},
		fields=["name", "title", "file_name", "url", "knowledge_source", "status", "error_message"],
		order_by="modified desc",
		limit_page_length=QUEUE_LIMIT,
	)
	counts = {"running": 0, "failed": 0}
	for r in frappe.get_list(
		"Knowledge Input",
		filters={"status": ["in", ["Pending", "Processing", "Error"]]},
		fields=["status", {"COUNT": "name", "as": "n"}],
		group_by="status",
		limit_page_length=0,
	):
		counts["failed" if r["status"] == "Error" else "running"] += r["n"]
	return {
		"counts": counts,
		"rows": [
			{
				"name": r["name"],
				"document": r["title"] or r["file_name"] or r["name"],
				"source": r["knowledge_source"],
				"status": r["status"],
				"error": (item_reason(r["error_message"], r.get("url"), r.get("file_name")) if r["status"] == "Error" else None),
			}
			for r in rows
		],
	}


# ---- retrieval quality -----------------------------------------------------


def p95(values: list[int]):
	if not values:
		return None
	vals = sorted(values)
	return vals[min(len(vals) - 1, round(0.95 * (len(vals) - 1)))]


def miss_kind(row: dict[str, Any], types: dict[str, str] | None = None) -> str | None:
	"""The one definition of a missed search, shared by the no-answer rate, weak matches and the missed list.

	``"no_results"`` when nothing came back; ``"low_score"`` when the top score is under that backend's own
	floor (``miss_below``; BM25, rank-fusion and unknown scales have no absolute floor, so only empty results
	count for them); otherwise ``None``.
	"""
	if not row["result_count"]:
		return "no_results"
	floor = miss_below((types or {}).get(row.get("knowledge_source")))
	if floor is not None and (row.get("top_score") or 0) < floor:
		return "low_score"
	return None


def summarize(rows: list[dict[str, Any]], types: dict[str, str] | None = None) -> dict[str, Any]:
	n = len(rows)
	if not n:
		return {
			"searches": 0,
			"avg_top_score": None,
			"zero_result_rate": None,
			"low_score_rate": None,
			"p95_latency_ms": None,
		}
	scored = [r["top_score"] for r in rows if r.get("top_score") is not None]
	kinds = [miss_kind(r, types) for r in rows]
	zero = kinds.count("no_results")
	low = kinds.count("low_score")
	return {
		"searches": n,
		"avg_top_score": round(statistics.fmean(scored), 3) if scored else None,
		"zero_result_rate": round(zero / n, 4),
		"low_score_rate": round(low / n, 4),
		"p95_latency_ms": p95([r["latency_ms"] for r in rows if r.get("latency_ms") is not None]),
	}


def daily_series(rows: list[dict[str, Any]], start, days: int, types: dict[str, str] | None = None) -> list[dict[str, Any]]:
	by_day: dict[Any, list[dict[str, Any]]] = defaultdict(list)
	for r in rows:
		by_day[getdate(r["creation"])].append(r)
	out = []
	for i in range(days):
		day = getdate(start) + timedelta(days=i)
		s = summarize(by_day.get(day, []), types)
		out.append(
			{
				"day": str(day),
				"searches": s["searches"],
				"avg_top_score": s["avg_top_score"],
				"zero_result_rate": s["zero_result_rate"],
			}
		)
	return out


def top_missed(rows: list[dict[str, Any]], types: dict[str, str] | None = None) -> list[dict[str, Any]]:
	"""Queries that came back empty or weak, grouped by normalised query across sources.

	Uses ``miss_kind``, the same definition as the no-answer rate plus weak matches on the Overview,
	so every listed query is counted in those two numbers. ``types`` maps source name to knowledge type.
	"""
	types = types or {}
	groups: dict[str, dict[str, Any]] = {}
	for r in rows:
		kind = miss_kind(r, types)
		if kind is None:
			continue
		empty = kind == "no_results"
		g = groups.setdefault(
			group_key(r["query_text"]),
			{"query": r["query_text"], "sources": {}, "count": 0, "empty": 0, "top_score": None},
		)
		g["count"] += 1
		g["empty"] += empty
		g["sources"][r["knowledge_source"]] = g["sources"].get(r["knowledge_source"], 0) + 1
		if not empty and r.get("top_score") is not None:
			g["top_score"] = max(g["top_score"] or 0, r["top_score"])
	out = []
	for g in sorted(groups.values(), key=lambda g: -g["count"])[:MAX_MISSED]:
		names = sorted(g["sources"], key=lambda n: (-g["sources"][n], n))
		out.append(
			{
				"query": g["query"],
				"source": names[0],
				"sources": names,
				"count": g["count"],
				# Scores of different backends are not comparable: only report one for a single source.
				"top_score": g["top_score"] if len(names) == 1 else None,
				"kind": "no_results" if g["empty"] == g["count"] else "low_score",
			}
		)
	return out


def usage_by_agent(rows: list[dict[str, Any]]) -> dict[str, Any]:
	runs_by_agent: dict[str, set] = defaultdict(set)
	searches: dict[str, int] = defaultdict(int)
	for r in rows:
		if not r.get("agent"):
			continue
		searches[r["agent"]] += 1
		if r.get("run_id"):
			runs_by_agent[r["agent"]].add(r["run_id"])
	all_runs = sorted({run for s in runs_by_agent.values() for run in s})
	cost_by_run: dict[str, float] = {}
	for i in range(0, len(all_runs), 500):
		for r in frappe.get_all(
			"Agent Run", filters={"name": ["in", all_runs[i : i + 500]]}, fields=["name", "cost"]
		):
			cost_by_run[r["name"]] = float(r["cost"] or 0)
	agents = [
		{"agent": a, "searches": n, "cost": round(sum(cost_by_run.get(x, 0) for x in runs_by_agent[a]), 4)}
		for a, n in sorted(searches.items(), key=lambda kv: -kv[1])
	]
	return {
		"available": True,
		"agents": agents,
		"total_searches": sum(searches.values()),
		"total_cost": round(sum(a["cost"] for a in agents), 4),
		"cost_note": _("Cost is the total of Agent Runs that searched knowledge, not the search alone."),
	}


def compute_citation_stats(runs: list[dict[str, Any]]) -> dict[str, Any]:
	"""Hit-rate of retrieved passages: how many numbered passages an answer actually cited with ``[n]``.

	``runs`` are Agent Run rows with ``response`` and ``knowledge_citations`` (the retrieved passages,
	numbered as the model saw them). Mirrors the run detail's "Cited 2 of 5": a marker only counts when it
	names a retrieved passage of that run.
	"""
	retrieved = cited_total = used_runs = 0
	by_source: dict[str, dict[str, int]] = defaultdict(lambda: {"retrieved": 0, "cited": 0})
	by_doc: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: {"retrieved": 0, "cited": 0})
	for run in runs:
		try:
			citations = json.loads(run.get("knowledge_citations") or "[]")
		except (TypeError, ValueError):
			continue
		if not isinstance(citations, list) or not citations:
			continue
		known = {int(c["n"]): c for c in citations if isinstance(c, dict) and str(c.get("n", "")).isdigit()}
		hit = {int(m) for m in _CITE_RE.findall(run.get("response") or "")} & set(known)
		used_runs += 1
		for n, c in known.items():
			source, title = str(c.get("source") or ""), str(c.get("title") or "Untitled")
			is_cited = n in hit
			retrieved += 1
			cited_total += is_cited
			for bucket in (by_source[source], by_doc[(source, title)]):
				bucket["retrieved"] += 1
				bucket["cited"] += is_cited
	if not retrieved:
		return {"available": True, "runs": 0, "retrieved": 0, "cited": 0, "hit_rate": None, "by_source": [], "never_cited": []}
	return {
		"available": True,
		"runs": used_runs,
		"retrieved": retrieved,
		"cited": cited_total,
		"hit_rate": round(cited_total / retrieved, 4),
		"by_source": sorted(
			(
				{"source": k, "retrieved": v["retrieved"], "cited": v["cited"], "hit_rate": round(v["cited"] / v["retrieved"], 4)}
				for k, v in by_source.items()
			),
			key=lambda r: -r["retrieved"],
		),
		"never_cited": sorted(
			(
				{"source": k[0], "title": k[1], "retrieved": v["retrieved"]}
				for k, v in by_doc.items()
				if v["cited"] == 0
			),
			key=lambda r: -r["retrieved"],
		)[:MAX_NEVER_CITED],
	}


def _citation_stats(since) -> dict[str, Any]:
	if not frappe.has_permission("Agent Run", "read"):
		return unavailable(_("You do not have access to agent runs."))
	runs = frappe.get_list(
		"Agent Run",
		filters=[["creation", ">=", since], ["knowledge_citations", "like", "[%"]],
		fields=["name", "response", "knowledge_citations"],
		limit_page_length=MAX_CITATION_RUNS,
	)
	return compute_citation_stats(runs)


def _log_rows(since, until=None, include_playground: bool = False) -> list[dict[str, Any]]:
	filters = [["creation", ">=", since]]
	if not include_playground:
		# "!=" is NULL-safe in frappe (ifnull), so rows written before the channel field still count.
		filters.append(["channel", "!=", "playground"])
	if until:
		filters.append(["creation", "<", until])
	return frappe.get_list(
		"Knowledge Retrieval Log",
		filters=filters,
		fields=LOG_FIELDS,
		order_by="creation asc",
		limit_page_length=MAX_LOG_ROWS,
	)


def _source_types() -> dict[str, str]:
	return {r["name"]: r["knowledge_type"] for r in frappe.get_list("Knowledge Source", fields=["name", "knowledge_type"], limit_page_length=0)}


@frappe.whitelist()
def get_overview(days: int = 7, include_playground=0) -> dict[str, Any]:
	"""Everything the Knowledge Overview tab shows, for the last ``days`` days."""
	if not frappe.has_permission("Knowledge Source", "read"):
		frappe.throw(_("Not permitted to view knowledge"), frappe.PermissionError)
	days = clamp_days(days)
	# Whole calendar days, today included: the window starts at midnight (days - 1) days ago.
	since = get_datetime(add_days(getdate(), -(days - 1)))
	prior_since = add_to_date(since, days=-days)

	out: dict[str, Any] = {"days": days, "health": _health(), "ingestion": _ingestion()}
	if frappe.has_permission("Knowledge Retrieval Log", "read"):
		with_pg = cint(include_playground) == 1
		rows = _log_rows(since, include_playground=with_pg)
		prior = _log_rows(prior_since, since, include_playground=with_pg)
		types = _source_types()
		out["retrieval"] = {
			"available": True,
			"current": summarize(rows, types),
			"prior": summarize(prior, types),
			"series": daily_series(rows, since, days, types),
			"low_score_threshold": LOW_SCORE,
		}
		out["usage"] = usage_by_agent(rows)
		out["missed"] = {"available": True, "rows": top_missed(rows, types)}
	else:
		reason = _("You do not have access to retrieval logs.")
		out["retrieval"], out["usage"], out["missed"] = (
			unavailable(reason),
			unavailable(reason),
			unavailable(reason),
		)
	out["citations"] = _citation_stats(since)
	return out


MAX_RETRY = 100


@frappe.whitelist(methods=["POST"])
def retry_failed_inputs(knowledge_source: str | None = None, inputs=None, confirm_all=0) -> dict[str, Any]:
	"""Re-queue failed Knowledge Inputs the caller may write: named ones, one source's, or all with ``confirm_all``.

	Each input is permission-checked; at most ``MAX_RETRY`` per request.
	"""
	if not frappe.has_permission("Knowledge Input", "write"):
		frappe.throw(_("Not permitted to retry Knowledge Inputs"), frappe.PermissionError)
	if not (knowledge_source or inputs or cint(confirm_all)):
		frappe.throw(_("Choose inputs or a knowledge source to retry, or confirm retrying everything"))
	filters: dict[str, Any] = {"status": RETRYABLE}
	if knowledge_source:
		filters["knowledge_source"] = knowledge_source
	if inputs:
		names = parse_list_arg(inputs, "inputs")
		if not all(isinstance(n, str) for n in names):
			frappe.throw(_("inputs must be a list of names"), frappe.ValidationError)
		filters["name"] = ["in", names]
	queued, failed = [], []
	for row in frappe.get_list("Knowledge Input", filters=filters, pluck="name", limit_page_length=MAX_RETRY):
		try:
			doc = frappe.get_doc("Knowledge Input", row)
			doc.check_permission("write")
			doc.status = "Pending"
			doc.error_message = None
			doc.save()
			doc.queue_processing()
			queued.append(row)
		except Exception as e:  # noqa: BLE001
			frappe.log_error(title="Knowledge retry failed", message=frappe.get_traceback())
			failed.append({"name": row, "error": friendly_reason(str(e))})
	return {"queued": queued, "failed": failed}
