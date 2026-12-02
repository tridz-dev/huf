"""Knowledge retrieval system."""

import time
from typing import Any, Dict, List, Optional, Union
import frappe
from frappe import _

from huf.ai.api_support import require_permission

from .api.safe_input import MAX_QUERY_CHARS
from .backends import get_backend, ChunkResult
from .ranking.score_merge import merge_rank
from .indexer import _build_backend_config
from .library import search_health
from .insights.retrieval_log import resolve_mode, write_log


def _chunk_ref(result) -> str | None:
	"""Citation reference: explicit ref, else a url/ref-like metadata key."""
	ref = getattr(result, "ref", None)
	if ref:
		return ref
	meta = getattr(result, "metadata", None) or {}
	for key in ("ref", "source_url", "url", "reference"):
		if meta.get(key):
			return str(meta[key])
	return None


def get_search_diagnostics(source_names: List[str], errored=()) -> List[Dict[str, Any]]:
	"""
	Return diagnostic info for why sources were skipped during search.
	Used when search returns empty to provide actionable feedback.
	`errored` names sources whose backend search raised (logged to Error Log).
	"""
	diagnostics = []
	for source_name in source_names:
		try:
			source = frappe.get_doc("Knowledge Source", source_name)
			reason = None
			if isinstance(errored, dict) and errored.get(source_name):
				# This search just failed (and may have flagged the source Error): show why.
				reason = errored[source_name]
			elif source.status != "Ready":
				reason = _("status is {0} (index not ready). Run 'Rebuild Index' or ensure Knowledge Inputs are processed.").format(
					source.status
				)
			elif source.disabled:
				reason = _("knowledge source is disabled")
			elif not frappe.has_permission("Knowledge Source", "read", source_name):
				reason = _("permission denied (requires read access to Knowledge Source)")
			elif source_name in errored:
				reason = (errored.get(source_name) if isinstance(errored, dict) else None) or _("search failed for this source (see Error Log)")
			elif (source.get("total_chunks") or 0) > 0:
				reason = _("no passage matched this query and its filters (the index has {0} chunks)").format(
					source.get("total_chunks")
				)
			else:
				reason = _("index may be empty (no chunks)")
			diagnostics.append({
				"source": source_name,
				"status": source.status,
				"reason": reason,
			})
		except (frappe.DoesNotExistError, frappe.ValidationError):
			diagnostics.append({"source": source_name, "status": None, "reason": _("source does not exist")})
		except Exception as e:
			diagnostics.append({"source": source_name, "status": None, "reason": str(e)})
	return diagnostics


def _per_source(value, source_name):
	"""A setting may be a scalar for every source or a ``{source: value}`` dict."""
	return value.get(source_name) if isinstance(value, dict) else value


def _input_labels(source_name: str) -> Dict[str, str]:
	"""Knowledge Input id -> searchable label (title and file name) for one source."""
	rows = frappe.get_all(
		"Knowledge Input", filters={"knowledge_source": source_name}, fields=["name", "title", "file_name"], limit_page_length=0
	)
	return {r["name"]: f"{r.get('title') or ''} {r.get('file_name') or ''}" for r in rows}


def _matches_document_filter(result, document_filter: str, labels: Dict[str, str]) -> bool:
	"""Case-insensitive "name contains" over the chunk title, its input's title/file name and its source title."""
	needle = document_filter.strip().lower()
	meta = result.metadata or {}
	parts = [result.title, meta.get("source_title"), meta.get("file_name"), labels.get(meta.get("input_id") or "")]
	return needle in " ".join(str(x or "") for x in parts).lower()


def run_search(
	query: str,
	sources: List[str],
	top_k: int = 5,
	filters: Optional[Dict[str, Any]] = None,
	ignore_permissions: bool = False,
	min_score=None,
	mode=None,
	document_filter: Optional[str] = None,
) -> Dict[str, Any]:
	"""Search sources and report what was kept and dropped.

	The single code path behind the agent tool (via ``knowledge_search``) and the
	playground. ``results`` are what an agent would receive; ``excluded`` are chunks
	cut by ``min_score``. ``stats`` carries per-source timing and diagnostics.
	"""
	started = time.monotonic()
	query = (query or "")[:MAX_QUERY_CHARS]  # backstop for callers that skipped the entry-point caps
	kept, excluded, per_source, errors = [], [], [], []
	dropped_by_filter = 0

	for source_name in sources:
		flagged = False
		info = {"source": source_name, "hits": 0, "skipped": None, "latency_ms": 0, "mode_applied": None, "mode_note": None}
		per_source.append(info)
		t0 = time.monotonic()
		try:
			source = frappe.get_doc("Knowledge Source", source_name)
			flagged = search_health.is_search_flagged(source)
			if source.status != "Ready" and not flagged:
				info["skipped"] = "not_ready"
				continue
			if source.disabled:
				info["skipped"] = "disabled"
				continue
			if not ignore_permissions and not frappe.has_permission("Knowledge Source", "read", source_name):
				info["skipped"] = "permission"
				continue

			info["knowledge_type"] = source.knowledge_type
			info["mode_applied"], info["mode_note"] = resolve_mode(source.knowledge_type, _per_source(mode, source_name))
			backend = get_backend(source.knowledge_type)()
			config = _build_backend_config(source)
			backend.initialize(source_name, config)
			info["metric"] = config.get("zvec_metric_type") if source.knowledge_type == "zvec" else None
			threshold = _per_source(min_score, source_name)
			labels = _input_labels(source_name) if document_filter else {}

			for backend_rank, result in enumerate(backend.search(query, top_k=top_k, filters=filters)):
				info["hits"] += 1
				if document_filter and not _matches_document_filter(result, document_filter, labels):
					dropped_by_filter += 1
					continue
				row = {
					"text": result.text,
					"title": result.title,
					"score": result.score,
					"chunk_id": result.chunk_id,
					"source": source_name,
					"metadata": result.metadata,
					"ref": _chunk_ref(result),
					"backend_rank": backend_rank,
				}
				if threshold is not None and (result.score or 0) < float(threshold):
					excluded.append(row)
				else:
					kept.append(row)
			search_health.record_success(source_name, flagged)
		except (frappe.DoesNotExistError, frappe.ValidationError):
			info["skipped"] = "missing"
		except Exception as exc:  # noqa: BLE001
			info["skipped"] = "error"
			info["error"] = search_health.reason_for(exc)
			errors.append({"source": source_name, "reason": info["error"]})
			frappe.log_error(title=frappe.get_traceback(), message=f"Knowledge search error for {source_name}")
			try:
				search_health.record_failure(source_name, info["error"])
			except Exception:
				frappe.log_error(title=frappe.get_traceback(), message=f"Search health update failed for {source_name}")
		finally:
			info["latency_ms"] = int((time.monotonic() - t0) * 1000)

	for info in per_source:
		info["kept"] = sum(1 for r in kept if r["source"] == info["source"])
	kept = merge_rank(kept, sources)
	for row in kept + excluded:
		row.pop("backend_rank", None)
	excluded.sort(key=lambda x: x["score"], reverse=True)
	return {
		"results": kept[:top_k],
		"excluded": excluded,
		"errors": errors,
		"stats": {
			"latency_ms": int((time.monotonic() - started) * 1000),
			"per_source": per_source,
			"dropped_by_min_score": len(excluded),
			"dropped_by_filter": dropped_by_filter,
		},
	}


def _knowledge_search(
	query: str,
	knowledge_source: str | None = None,
	knowledge_sources: list[str] | None = None,
	top_k: int = 5,
	filters: dict[str, Any] | None = None,
	ignore_permissions: bool = False,
	min_score=None,
	mode=None,
	agent: str | None = None,
	log: bool = True,
	errors_out: list | None = None,
	skipped_out: list | None = None,
) -> list[dict[str, Any]]:
	"""Internal search used by the agent tool and adapters (trusted callers only).

	Args:
		ignore_permissions: skip the Knowledge Source read check (agent context)
		agent: agent name recorded in the retrieval log
		log: write a Knowledge Retrieval Log row per searched source
	"""
	if not query or not query.strip():
		return []

	if knowledge_source:
		sources = [knowledge_source]
	elif knowledge_sources:
		sources = knowledge_sources
	else:
		frappe.throw(_("Either knowledge_source or knowledge_sources is required"))

	outcome = run_search(
		query, sources, top_k=top_k, filters=filters, ignore_permissions=ignore_permissions, min_score=min_score, mode=mode
	)
	if log:
		_log_outcome(query, outcome, top_k, min_score, agent)
	if errors_out is not None:
		errors_out.extend(outcome["errors"])
	if skipped_out is not None:
		skipped_out.extend(
			{"source": i["source"], "why": i["skipped"]} for i in outcome["stats"]["per_source"] if i["skipped"]
		)
	return outcome["results"]


@frappe.whitelist(methods=["POST"])
def knowledge_search(
	query: str,
	knowledge_source: str | None = None,
	knowledge_sources: list[str] | str | None = None,
	top_k=5,  # untyped on purpose: parse_int_arg answers a bad value with a ValidationError, not Frappe's type error
	filters: dict[str, Any] | str | None = None,
	min_score=None,
	mode=None,
) -> list[dict[str, Any]]:
	"""Search for relevant knowledge chunks (HTTP entry point).

	Always runs with the caller's permissions and always logs without an agent:
	a client cannot pick the logged agent, skip permissions or skip logging.
	"""
	from huf.ai.knowledge.api.safe_input import (
		MAX_TOP_K,
		cap_names,
		cap_query,
		check_filters,
		parse_int_arg,
		parse_list_arg,
	)

	query = cap_query(query)
	top_k = parse_int_arg(top_k, "top_k", 5, 1, MAX_TOP_K)
	filters = check_filters(filters)
	knowledge_sources = cap_names(parse_list_arg(knowledge_sources, "knowledge_sources"))
	if not all(isinstance(n, str) for n in knowledge_sources) or (
		knowledge_source is not None and not isinstance(knowledge_source, str)
	):
		frappe.throw(_("Knowledge source names must be text"), frappe.ValidationError)
	names = [knowledge_source] if knowledge_source else list(knowledge_sources)
	for name in names:
		require_permission(frappe.has_permission("Knowledge Source", "read", name), "Not permitted to read this Knowledge Source")
	return _knowledge_search(
		query,
		knowledge_source=knowledge_source,
		knowledge_sources=knowledge_sources,
		top_k=top_k,
		filters=filters,
		ignore_permissions=False,
		min_score=min_score,
		mode=mode,
		agent=None,
		log=True,
	)


def _log_outcome(query, outcome, top_k, min_score, agent, channel: str = "agent") -> None:
	run_id = getattr(frappe.flags, "huf_current_agent_run_id", None)
	by_source: dict[str, list[float]] = {}
	for row in outcome["results"] + outcome["excluded"]:
		by_source.setdefault(row["source"], []).append(row["score"])
	for info in outcome["stats"]["per_source"]:
		if info["skipped"]:
			continue
		scores = by_source.get(info["source"], [])
		threshold = _per_source(min_score, info["source"])
		kept = [0] * info["kept"] if "kept" in info else [x for x in scores if threshold is None or x >= float(threshold)]
		below = sum(1 for r in outcome["excluded"] if r["source"] == info["source"]) if "kept" in info else len(scores) - len(kept)
		write_log(
			query=query,
			source=info["source"],
			result_count=len(kept),
			top_score=max(scores) if scores else None,
			latency_ms=info["latency_ms"],
			below_threshold=below,
			min_score=float(threshold) if threshold is not None else None,
			top_k=int(top_k),
			agent=agent,
			run_id=run_id,
			channel=channel,
		)


def get_mandatory_knowledge(agent_name: str) -> list[dict[str, Any]]:
	"""
	Get mandatory knowledge sources for an agent.
	
	Returns list of knowledge source configurations with mode='Mandatory'.
	"""
	agent = frappe.get_doc("Agent", agent_name)
	
	mandatory_sources = []
	for ak in agent.get("agent_knowledge", []):
		if ak.mode == "Mandatory" and ak.get("enabled", 1):
			mandatory_sources.append({
				"knowledge_source": ak.knowledge_source,
				"priority": ak.priority or 0,
				"max_chunks": ak.max_chunks or 5,
				"token_budget": ak.token_budget or 2000,
			})
	
	# Sort by priority (higher first)
	mandatory_sources.sort(key=lambda x: x["priority"], reverse=True)
	
	return mandatory_sources


def get_optional_knowledge(agent_name: str) -> list[dict[str, Any]]:
	"""
	Get optional knowledge sources for an agent.
	
	Returns list of knowledge source configurations with mode='Optional'.
	"""
	agent = frappe.get_doc("Agent", agent_name)
	
	optional_sources = []
	for ak in agent.get("agent_knowledge", []):
		if ak.mode == "Optional" and ak.get("enabled", 1):
			optional_sources.append({
				"knowledge_source": ak.knowledge_source,
				"priority": ak.priority or 0,
				"max_chunks": ak.max_chunks or 5,
				"token_budget": ak.token_budget or 2000,
			})
	
	return optional_sources
