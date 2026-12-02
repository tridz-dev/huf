"""Knowledge retrieval system."""

import time
from typing import Any, Dict, List, Optional
import frappe
from frappe import _

from huf.ai.api_support import require_permission

from .backends import get_backend, ChunkResult, score_kind_for
from .indexer import _build_backend_config
from .insights.retrieval_log import resolve_mode, write_log
from .pipeline.stages.enrich_questions import collapse_question_hits
from .ranking.score_merge import merge_rank
from .rerank import RerankConfig, apply_rerank, config_from_source, resolve_rerank_config
from .scoring import apply_normalization, order_results, passes_threshold, resolve_threshold_mode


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


def images_for_result(metadata, can_read=None) -> list[dict]:
	"""``[{input, file, page, caption, url}]`` for an image chunk, else ``[]``.

	``can_read(input_name)`` is the access check; refs it denies are dropped.
	"""
	meta = metadata or {}
	ref = meta.get("image_ref")
	if meta.get("modality") != "image" or not isinstance(ref, dict) or not ref.get("input"):
		return []
	if can_read is not None and not can_read(ref["input"]):
		return []
	from .api.images import image_url

	return [
		{
			"input": ref["input"],
			"file": ref.get("file"),
			"page": ref.get("page"),
			"caption": meta.get("image_caption") or "",
			"url": image_url(ref["input"], ref.get("page")),
		}
	]


DEFAULT_MAX_PARENT_CHARS = 4000
PARENT_CHILD_STRATEGY = "Parent-Child"
EXPAND_OVERRIDE_ON = "On"
EXPAND_OVERRIDE_OFF = "Off"


def expand_parents_enabled(chunking_strategy: Optional[str], override: Optional[str] = None) -> bool:
	"""Whether a source's hits are expanded to parent text.

	Parent expansion only exists for Parent-Child sources (Sentence sources have no parents, so
	this is a no-op for them). ``override`` is the agent-level Agent Knowledge setting: ``Off``
	disables expansion for that agent, blank or ``On`` inherits the source default.
	"""
	if chunking_strategy != PARENT_CHILD_STRATEGY:
		return False
	return override != EXPAND_OVERRIDE_OFF


def _agent_expand_overrides(agent_name: Optional[str]) -> Dict[str, str]:
	"""``{knowledge_source: "On"|"Off"}`` from the agent's Agent Knowledge rows (blank = inherit)."""
	if not agent_name:
		return {}
	try:
		rows = frappe.get_all(
			"Agent Knowledge",
			filters={"parent": agent_name, "parenttype": "Agent"},
			fields=["knowledge_source", "expand_parents", "idx"],
			order_by="idx asc",
		)
	except Exception:  # noqa: BLE001
		return {}
	overrides: Dict[str, str] = {}
	for r in rows:
		if r.get("expand_parents"):
			overrides.setdefault(r.knowledge_source, r.expand_parents)
	return overrides


def expand_parent_results(
	results: List[Dict[str, Any]],
	parents: Dict[tuple, Dict[str, Any]],
	max_chars: int = DEFAULT_MAX_PARENT_CHARS,
	expandable: Optional[set] = None,
) -> List[Dict[str, Any]]:
	"""Replace matched child text with its parent text (pure; no DB access).

	``results`` must be ordered best-first. ``parents`` maps ``(source, parent_id)`` to
	``{"text", "page_start", "page_end"}``. Only results from ``expandable`` sources (all when
	``None``) carrying a known ``metadata.parent_id`` are changed. Each parent is emitted once,
	at the rank of its best child (so its score is the best child's score). Citation fields
	(``chunk_id``, ``ref``, ``title``, ``score``) are unchanged; the matched child is kept in
	``metadata.matched_child_text``; the child's page refs win over the parent's.
	"""
	out: List[Dict[str, Any]] = []
	emitted: set = set()
	for item in results:
		meta = dict(item.get("metadata") or {})
		pid = meta.get("parent_id")
		source = item.get("source")
		key = (source, pid)
		if not pid or (expandable is not None and source not in expandable) or key not in parents:
			out.append(item)
			continue
		if key in emitted:
			continue
		emitted.add(key)
		parent = parents[key]
		meta.setdefault("page", parent.get("page_start"))
		meta.setdefault("page_end", parent.get("page_end"))
		meta["matched_child_text"] = item.get("text")
		meta["parent_id"] = pid
		meta["parent_expanded"] = True
		new_item = dict(item)
		new_item["text"] = (parent.get("text") or "")[:max_chars]
		new_item["metadata"] = meta
		out.append(new_item)
	return out


def fetch_parents(pairs: List[tuple]) -> Dict[tuple, Dict[str, Any]]:
	"""Load parents for ``(source, parent_id)`` pairs with one query.

	Callers must have checked read permission on each source already; parents are derived
	from that source, so they are read without a second per-row permission check.
	"""
	if not pairs:
		return {}
	sources = sorted({s for s, _ in pairs})
	pids = sorted({p for _, p in pairs})
	rows = frappe.get_all(
		"Knowledge Parent Chunk",
		filters={"knowledge_source": ["in", sources], "parent_id": ["in", pids]},
		fields=["knowledge_source", "parent_id", "text", "page_start", "page_end"],
		ignore_permissions=True,
	)
	wanted = set(pairs)
	return {
		(r.knowledge_source, r.parent_id): {"text": r.text, "page_start": r.page_start, "page_end": r.page_end}
		for r in rows
		if (r.knowledge_source, r.parent_id) in wanted
	}


def _apply_parent_expansion(results: List[Dict[str, Any]], expandable: set) -> List[Dict[str, Any]]:
	"""Expand the final hits of the ``expandable`` sources (one parent query per search)."""
	if not expandable or not results:
		return results
	pairs = []
	for r in results:
		pid = (r.get("metadata") or {}).get("parent_id")
		if pid and r.get("source") in expandable:
			pairs.append((r["source"], pid))
	if not pairs:
		return results
	parents = fetch_parents(pairs)
	return expand_parent_results(results, parents, DEFAULT_MAX_PARENT_CHARS, expandable)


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
			if source.status != "Ready":
				reason = _("status is {0} (index not ready). Run 'Rebuild Index' or ensure Knowledge Inputs are processed.").format(
					source.status
				)
			elif source.disabled:
				reason = _("knowledge source is disabled")
			elif not frappe.has_permission("Knowledge Source", "read", source_name):
				reason = _("permission denied (requires read access to Knowledge Source)")
			elif source_name in errored:
				reason = _("search failed for this source (see Error Log)")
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
	overrides = _agent_rerank_overrides(agent_name)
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

	from .rerank.registry import get_reranker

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


def _order_merged(per_source: Dict[str, List[Dict[str, Any]]], sources: List[str], limit: int) -> List[Dict[str, Any]]:
	"""Merge per-source hits into one best-first list of at most ``limit`` rows.

	Comparable scores (one source, one shared score kind, or a ``norm_score`` on every
	row) use ``order_results``; otherwise sources on incompatible scales are fused by
	reciprocal rank (``merge_rank``) so no source crowds out the rest.
	"""
	flat = [r for rows in per_source.values() for r in rows]
	kinds = {r.get("score_kind") or "unknown" for r in flat}
	comparable = (
		len(per_source) <= 1
		or (len(kinds) == 1 and "unknown" not in kinds)
		or all(r.get("norm_score") is not None for r in flat)
	)
	if comparable:
		return order_results(per_source, limit)
	return merge_rank(flat, sources)[:limit]


def run_search(
	query: str,
	sources: List[str],
	top_k: int = 5,
	filters: Optional[Dict[str, Any]] = None,
	ignore_permissions: bool = False,
	min_score=None,
	mode=None,
	document_filter: Optional[str] = None,
	threshold_mode=None,
	agent_name: Optional[str] = None,
) -> Dict[str, Any]:
	"""Search sources and report what was kept and dropped.

	The single code path behind the agent tool (via ``_knowledge_search``), the HTTP
	search and the playground. ``results`` are what an agent would receive (normalized,
	thresholded, optionally reranked and parent-expanded); ``excluded`` are chunks cut by
	the score threshold. ``stats`` carries per-source timing, diagnostics and rerank info.

	``min_score`` / ``mode`` / ``threshold_mode`` may be scalars or ``{source: value}``
	dicts; an unset ``min_score`` / ``threshold_mode`` falls back to the source's
	``default_min_score`` / ``score_threshold_mode``. ``agent_name`` selects the agent's
	rerank and parent-expansion overrides.
	"""
	started = time.monotonic()
	excluded, per_source = [], []
	kept_by_source: Dict[str, List[Dict[str, Any]]] = {}
	expandable: set = set()
	dropped_by_filter = 0
	best_excluded = None

	rerank_config = _resolve_rerank(sources, agent_name)
	fetch_k = max(top_k, rerank_config.candidates) if rerank_config.enabled else top_k
	expand_overrides = _agent_expand_overrides(agent_name)

	access_cache: Dict[str, bool] = {}

	def _can_read_image(input_name: str) -> bool:
		if input_name not in access_cache:
			from .api.images import can_read_image

			access_cache[input_name] = can_read_image(input_name)
		return access_cache[input_name]

	for source_name in sources:
		info = {"source": source_name, "hits": 0, "skipped": None, "latency_ms": 0, "mode_applied": None, "mode_note": None}
		per_source.append(info)
		t0 = time.monotonic()
		try:
			source = frappe.get_doc("Knowledge Source", source_name)
			if source.status != "Ready":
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
			config = _build_backend_config(source)
			backend_class = get_backend(source.knowledge_type)
			backend = backend_class()
			backend.initialize(source_name, config)
			labels = _input_labels(source_name) if document_filter else {}

			results = backend.search(query, top_k=fetch_k, filters=filters)
			apply_normalization(results, score_kind_for(source.knowledge_type, config, backend_class))
			t_mode = resolve_threshold_mode(
				_per_source(threshold_mode, source_name) or getattr(source, "score_threshold_mode", None)
			)
			floor = _per_source(min_score, source_name)
			if floor is None:
				floor = getattr(source, "default_min_score", None)

			rows = []
			for result in results:
				info["hits"] += 1
				if document_filter and not _matches_document_filter(result, document_filter, labels):
					dropped_by_filter += 1
					continue
				row = {
					"text": result.text,
					"title": result.title,
					"score": result.score,
					"score_kind": getattr(result, "score_kind", None),
					"norm_score": getattr(result, "norm_score", None),
					"chunk_id": result.chunk_id,
					"source": source_name,
					"metadata": result.metadata,
					"ref": _chunk_ref(result),
				}
				if getattr(source, "index_images", 0):
					row["images"] = images_for_result(result.metadata, _can_read_image)
				if passes_threshold(row, floor, t_mode):
					rows.append(row)
					continue
				excluded.append(row)
				key = "norm_score" if t_mode == "normalized" else "score"
				if best_excluded is None or (row[key] or 0) > (best_excluded[key] or 0):
					best_excluded = {
						"score": row["score"],
						"norm_score": row["norm_score"],
						"score_kind": row["score_kind"],
						"mode": t_mode,
					}
			kept_by_source[source_name] = collapse_question_hits(rows)
			if expand_parents_enabled(getattr(source, "chunking_strategy", None), expand_overrides.get(source_name)):
				expandable.add(source_name)
		except (frappe.DoesNotExistError, frappe.ValidationError):
			info["skipped"] = "missing"
		except Exception:
			info["skipped"] = "error"
			frappe.log_error(title=frappe.get_traceback(), message=f"Knowledge search error for {source_name}")
		finally:
			info["latency_ms"] = int((time.monotonic() - t0) * 1000)

	for info in per_source:
		info["kept"] = len(kept_by_source.get(info["source"], []))

	rerank_info = None
	if rerank_config.enabled and kept_by_source:
		# Rerank once, after the cross-source merge.
		reranked = _run_rerank(query, _order_merged(kept_by_source, sources, fetch_k), rerank_config, top_k)
		results, rerank_info, rerank_dropped = reranked["items"], reranked["info"], reranked["dropped"]
	else:
		results, rerank_dropped = _order_merged(kept_by_source, sources, top_k), 0
	results = _apply_parent_expansion(results, expandable)

	excluded.sort(key=lambda x: x["score"] or 0, reverse=True)
	return {
		"results": results,
		"excluded": excluded,
		"best_excluded": best_excluded,
		"stats": {
			"latency_ms": int((time.monotonic() - started) * 1000),
			"per_source": per_source,
			"dropped_by_min_score": len(excluded),
			"dropped_by_rerank": rerank_dropped,
			"dropped_by_filter": dropped_by_filter,
			"rerank": rerank_info,
		},
	}


def _search_outcome(
	query: str,
	knowledge_source: Optional[str] = None,
	knowledge_sources: Optional[List[str]] = None,
	top_k: int = 5,
	filters: Optional[Dict[str, Any]] = None,
	ignore_permissions: bool = False,
	min_score=None,
	mode=None,
	threshold_mode=None,
	agent_name: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
	"""Run ``run_search`` inside a trace span; ``None`` for an empty query."""
	from huf.ai.observability.redact import content_hash
	from huf.ai.observability.spans import recorded_span

	if not query or not query.strip():
		return None
	if knowledge_source:
		sources = [knowledge_source]
	elif knowledge_sources:
		sources = knowledge_sources
	else:
		frappe.throw(_("Either knowledge_source or knowledge_sources is required"))

	attrs = {"sources": list(sources)[:20], "top_k": top_k, "query_len": len(query or ""),
		"query_hash": content_hash(query or "")}
	with recorded_span("knowledge_retrieval", "knowledge_search", attrs) as span:
		outcome = run_search(
			query, sources, top_k=top_k, filters=filters, ignore_permissions=ignore_permissions,
			min_score=min_score, mode=mode, threshold_mode=threshold_mode, agent_name=agent_name,
		)
		results = outcome["results"]
		excluded_count = len(outcome["excluded"]) + outcome["stats"].get("dropped_by_rerank", 0)
		span.set_attr("result_count", len(results))
		span.set_attr("top_score", max((r.get("score") or 0 for r in results), default=None))
		span.set_attr("excluded_count", excluded_count)
		span.set_attr("rerank_applied", bool((outcome["stats"].get("rerank") or {}).get("applied")))
	# Side channel for callers that only get the result list (the agent tool's below-threshold message).
	frappe.local.knowledge_search_stats = {"excluded": excluded_count, "best_excluded": outcome.get("best_excluded")}
	return outcome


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
	threshold_mode=None,
	agent_name: str | None = None,
) -> list[dict[str, Any]]:
	"""Internal search used by the agent tool and adapters (trusted callers only).

	Args:
		ignore_permissions: skip the Knowledge Source read check (agent context)
		agent: agent name recorded in the retrieval log; also selects the agent's
			rerank / parent-expansion overrides unless ``agent_name`` is given
		log: write a Knowledge Retrieval Log row per searched source
	"""
	outcome = _search_outcome(
		query, knowledge_source, knowledge_sources, top_k, filters, ignore_permissions,
		min_score, mode, threshold_mode, agent_name or agent,
	)
	if outcome is None:
		return []
	if log:
		_log_outcome(query, outcome, top_k, min_score, agent)
	return outcome["results"]


@frappe.whitelist(methods=["POST"])
def knowledge_search(
	query: str,
	knowledge_source: str | None = None,
	knowledge_sources: list[str] | str | None = None,
	top_k: int = 5,
	filters: dict[str, Any] | str | None = None,
	min_score=None,
	mode=None,
	threshold_mode: str | None = None,
	agent_name: str | None = None,
) -> list[dict[str, Any]]:
	"""Search for relevant knowledge chunks (HTTP entry point).

	Always runs with the caller's permissions and always logs without an agent:
	a client cannot pick the logged agent, skip permissions or skip logging.
	``agent_name`` only selects that agent's rerank / parent-expansion overrides
	(never logged). ``min_score`` / ``threshold_mode`` (``raw`` | ``normalized``)
	override each source's ``default_min_score`` / ``score_threshold_mode``.
	"""
	if isinstance(knowledge_sources, str):
		knowledge_sources = frappe.parse_json(knowledge_sources)
	if isinstance(filters, str):
		filters = frappe.parse_json(filters)
	names = [knowledge_source] if knowledge_source else list(knowledge_sources or [])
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
		threshold_mode=threshold_mode,
		agent_name=agent_name,
	)


def knowledge_search_detailed(
	query: str,
	knowledge_source: Optional[str] = None,
	knowledge_sources: Optional[List[str]] = None,
	top_k: int = 5,
	filters: Optional[Dict[str, Any]] = None,
	min_score: Optional[float] = None,
	threshold_mode: Optional[str] = None,
	agent_name: Optional[str] = None,
) -> Dict[str, Any]:
	"""Like ``knowledge_search`` but also reports what the score threshold excluded (not logged).

	Returns ``{"results", "excluded", "best_excluded", "rerank"}`` where ``excluded`` counts
	hits dropped by the threshold (and by the reranker's min score) and ``best_excluded`` is
	the best dropped hit's ``{"score", "norm_score", "score_kind", "mode"}`` (or ``None``).
	Knowledge Source read permission is always enforced.
	"""
	outcome = _search_outcome(
		query, knowledge_source, knowledge_sources, top_k, filters, False, min_score, None, threshold_mode, agent_name
	)
	if outcome is None:
		return {"results": [], "excluded": 0, "best_excluded": None, "rerank": None}
	return {
		"results": outcome["results"],
		"excluded": len(outcome["excluded"]) + outcome["stats"].get("dropped_by_rerank", 0),
		"best_excluded": outcome.get("best_excluded"),
		"rerank": outcome["stats"].get("rerank"),
	}


def _log_outcome(query, outcome, top_k, min_score, agent) -> None:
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
