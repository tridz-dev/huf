"""Rerank step of knowledge search (agent overrides, egress policy, never raises)."""

from typing import Any, Dict, List, Optional

import frappe

from ..rerank import RerankConfig, apply_rerank, config_from_source, resolve_rerank_config


def _agent_rerank_overrides(agent_name: Optional[str]) -> Dict[str, str]:
	"""``{knowledge_source: "On"|"Off"}`` from the agent's Agent Knowledge rows (blank = inherit)."""
	if not agent_name:
		return {}
	try:
		rows = frappe.get_all(
			"Agent Knowledge",
			filters={"parent": agent_name, "parenttype": "Agent"},
			fields=["knowledge_source", "rerank_enabled", "idx"],
			order_by="idx asc",
		)
	except Exception:  # noqa: BLE001
		return {}
	return {r.knowledge_source: r.rerank_enabled for r in rows if r.get("rerank_enabled")}


def _resolve_rerank(sources: List[str], agent_name: Optional[str]) -> RerankConfig:
	"""Effective rerank config for this query (disabled unless a readable source opts in)."""
	from huf.ai.knowledge import retriever  # late lookup: ``retriever._agent_rerank_overrides`` is the override seam

	overrides = retriever._agent_rerank_overrides(agent_name)
	pairs = []
	for name in _ordered_by_agent_idx(sources, agent_name):
		try:
			if not frappe.has_permission("Knowledge Source", "read", name):
				continue
			doc = frappe.get_doc("Knowledge Source", name)
			if doc.disabled or doc.status != "Ready":
				continue
			pairs.append((name, config_from_source(doc, name)))
		except Exception:  # noqa: BLE001
			continue
	return resolve_rerank_config(pairs, overrides)


def _ordered_by_agent_idx(sources: List[str], agent_name: Optional[str]) -> List[str]:
	if not agent_name:
		return list(sources)
	try:
		order = frappe.get_all(
			"Agent Knowledge", filters={"parent": agent_name, "parenttype": "Agent"},
			fields=["knowledge_source", "idx"], order_by="idx asc",
		)
	except Exception:  # noqa: BLE001
		return list(sources)
	rank = {}
	for r in order:
		rank.setdefault(r.knowledge_source, r.idx)
	return sorted(sources, key=lambda n: rank.get(n, 10**9))


def _rerank_blocked_reason(config: RerankConfig) -> Optional[str]:
	"""Why this config must not run (data egress policy), else ``None``."""
	if not config.model:
		return "no_model"
	local = False
	if config.provider:
		local = bool(frappe.db.get_value("AI Provider", config.provider, "is_local_llm"))
	if not local and not config.allow_external:
		return "external_not_allowed"
	return None


def _run_rerank(query: str, merged: List[Dict[str, Any]], config: RerankConfig, top_k: int) -> Dict[str, Any]:
	"""Rerank merged candidates; never raises. Returns ``{"items", "info", "dropped"}``."""
	from huf.ai.observability.spans import recorded_span

	from ..rerank.registry import get_reranker

	info = {"applied": False, "source": config.source, "provider": config.provider,
		"model": config.model, "skipped_reason": None}
	blocked = _rerank_blocked_reason(config)
	if blocked:
		info["skipped_reason"] = blocked
		return {"items": merged[:top_k], "info": info, "dropped": 0}
	attrs = {"model": config.model, "provider": config.provider, "candidates": len(merged),
		"config_source": config.source}
	try:
		with recorded_span("knowledge_retrieval", "rerank", attrs) as span:
			reranker = get_reranker(config.reranker)
			reranker.configure(config)
			outcome = apply_rerank(query, merged, config, reranker, top_k)
			span.set_attr("applied", outcome.applied)
			span.set_attr("skipped_reason", outcome.skipped_reason)
			span.set_attr("latency_ms", outcome.latency_ms)
			span.set_attr("cost_estimate", outcome.cost_estimate)
	except Exception:  # noqa: BLE001  (rerank must never break search)
		frappe.log_error(title=frappe.get_traceback(), message="Knowledge rerank error")
		info["skipped_reason"] = "error"
		return {"items": merged[:top_k], "info": info, "dropped": 0}
	info.update(applied=outcome.applied, skipped_reason=outcome.skipped_reason,
		latency_ms=outcome.latency_ms, cost_estimate=outcome.cost_estimate)
	return {"items": outcome.items, "info": info, "dropped": outcome.dropped_below_min}
