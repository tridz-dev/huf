"""Retrieval playground backend: one search, with the knobs and the reasons.

Runs ``retriever.run_search``, the same code path the agent tool uses, and adds
diagnostics, a token preview of what the agent would receive and the agents a
tuned setting can be applied to.
"""

import json
from typing import Any, Dict, List, Optional  # noqa: UP035

import frappe
from frappe import _

from ..ranking.score_scale import score_scale
from ..retriever import _log_outcome, get_search_diagnostics, run_search
from .retrieval_log import NOT_AVAILABLE, modes_for

DEFAULT_TOKEN_BUDGET = 4000
MAX_TOP_K = 50
CHARS_PER_TOKEN = 4

SKIP_REASONS = {
	"not_ready": "Index is not ready",
	"disabled": "Source is disabled",
	"permission": "No read access",
	"missing": "Source does not exist",
	"error": "Search failed",
}


def estimate_tokens(text: str) -> int:
	return -(-len(text or "") // CHARS_PER_TOKEN)


def parse_json(value, default=None):
	if isinstance(value, str):
		try:
			return json.loads(value) if value.strip() else default
		except ValueError:
			return default
	return value if value is not None else default


def parse_sources(knowledge_source: str, sources) -> list[str]:
	names = parse_json(sources, None) or []
	if isinstance(names, str):
		names = [names]
	if knowledge_source:
		names = [knowledge_source, *names]
	return list(dict.fromkeys(n for n in names if n))


def token_preview(results: list[dict[str, Any]], budget: int) -> dict[str, Any]:
	"""Segments the agent would see, in order, cut where the budget runs out."""
	used, segments = 0, []
	for i, row in enumerate(results, 1):
		tokens = estimate_tokens(row["text"])
		fits = used + tokens <= budget
		segments.append(
			{"rank": i, "tokens": tokens, "included": fits, "title": row.get("title"), "text": row["text"]}
		)
		if fits:
			used += tokens
	return {"budget": budget, "used": used, "segments": segments, "estimated": True}


def playground_search(
	knowledge_source: str,
	query: str,
	top_k: int = 5,
	mode: str | None = None,
	min_score: float | None = None,
	filters=None,
	sources=None,
	document_filter: str | None = None,
	token_budget: int | None = None,
) -> dict[str, Any]:
	from ..api.safe_input import (
		MAX_DOCUMENT_FILTER_CHARS,
		cap_names,
		check_filters,
		parse_int_arg,
		require_query,
	)

	query = require_query(query)
	top_k = parse_int_arg(top_k, "top_k", 5, 1, MAX_TOP_K)
	filters = check_filters(filters)
	if not isinstance(document_filter or "", str) or len(document_filter or "") > MAX_DOCUMENT_FILTER_CHARS:
		frappe.throw(_("The document filter is too long."), frappe.ValidationError)
	names = cap_names(parse_sources(knowledge_source, sources))
	for name in names:
		if not frappe.has_permission("Knowledge Source", "read", name):
			frappe.throw(_("Not permitted to read Knowledge Source {0}").format(name), frappe.PermissionError)

	min_score = float(min_score) if min_score not in (None, "") else None
	outcome = run_search(
		query,
		names,
		top_k=top_k,
		filters=filters or None,
		min_score=min_score,
		mode=mode or None,
		document_filter=(document_filter or "").strip() or None,
	)
	_log_outcome(query, outcome, top_k, min_score, None, channel="playground")
	results, excluded, stats = outcome["results"], outcome["excluded"], outcome["stats"]

	skipped = [i for i in stats["per_source"] if i["skipped"]]
	errored = {i["source"] for i in skipped if i["skipped"] == "error"}
	diagnostics = get_search_diagnostics([i["source"] for i in skipped], errored=errored) if skipped else []
	if not results and not excluded and not skipped:
		diagnostics = get_search_diagnostics(names)

	scales = {i["source"]: score_scale(i.get("knowledge_type"), i.get("metric")) for i in stats["per_source"]}
	for i in stats["per_source"]:
		i["score_kind"] = scales[i["source"]]["kind"]
		i["suggested_min_score"] = scales[i["source"]]["suggested_min"]
		i["supported_modes"] = modes_for(i.get("knowledge_type"))
	budget = int(token_budget or 0) or DEFAULT_TOKEN_BUDGET
	return {
		"results": results,
		"excluded": excluded,
		"errors": outcome.get("errors", []),
		"diagnostics": diagnostics,
		"stats": {
			**stats,
			"top_k": top_k,
			"min_score": min_score,
			"mode_requested": mode or None,
			"not_available": NOT_AVAILABLE,
			"returned": len(results),
			"skip_labels": {i["source"]: SKIP_REASONS.get(i["skipped"], i["skipped"]) for i in skipped},
		},
		"score_scales": scales,
		"modes": {i["source"]: modes_for(i.get("knowledge_type")) for i in stats["per_source"]},
		"token_preview": token_preview(results, budget),
	}


def attached_agents(knowledge_source: str) -> list[dict[str, Any]]:
	"""Agents that have this source in their knowledge table, with current settings."""
	if not frappe.has_permission("Knowledge Source", "read", knowledge_source):
		return []
	rows = frappe.get_all(
		"Agent Knowledge",
		filters={"knowledge_source": knowledge_source, "parenttype": "Agent"},
		fields=["parent", "max_chunks", "min_score", "search_mode", "token_budget"],
		limit_page_length=100,
	)
	out = []
	for r in rows:
		if frappe.has_permission("Agent", "write", r["parent"]):
			label = frappe.db.get_value("Agent", r["parent"], "agent_name") or r["parent"]
			out.append(
				{
					"agent": r["parent"],
					"label": label,
					**{k: r[k] for k in ("max_chunks", "min_score", "search_mode", "token_budget")},
				}
			)
	return out


def apply_to_agent(
	agent: str, knowledge_source: str, top_k=None, min_score=None, mode=None
) -> dict[str, Any]:
	doc = frappe.get_doc("Agent", agent)
	doc.check_permission("write")
	row = next((r for r in doc.get("agent_knowledge", []) if r.knowledge_source == knowledge_source), None)
	if not row:
		frappe.throw(_("{0} is not attached to agent {1}").format(knowledge_source, agent))
	# Partial apply: only fields the caller sent are written; everything else is left alone.
	if top_k not in (None, ""):
		row.max_chunks = max(1, min(int(top_k), MAX_TOP_K))
	if min_score is not None:
		row.min_score = float(min_score) if min_score != "" else 0
	if mode is not None:
		mode = str(mode).strip().capitalize()
		row.search_mode = mode if mode in ("Keyword", "Vector", "Hybrid") else ""
	doc.save()
	return {
		"agent": agent,
		"max_chunks": row.max_chunks,
		"min_score": row.min_score,
		"search_mode": row.search_mode,
	}
