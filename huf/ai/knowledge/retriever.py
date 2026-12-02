"""Knowledge retrieval system."""

from typing import List, Dict, Any, Optional
import frappe
from frappe import _

from .backends import get_backend, ChunkResult, score_kind_for
from .scoring import apply_normalization, order_results, passes_threshold, resolve_threshold_mode
from .indexer import _build_backend_config
from .pipeline.stages.enrich_questions import collapse_question_hits
from .rerank import RerankConfig, apply_rerank, config_from_source, resolve_rerank_config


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


def get_search_diagnostics(source_names: List[str]) -> List[Dict[str, Any]]:
	"""
	Return diagnostic info for why sources were skipped during search.
	Used when search returns empty to provide actionable feedback.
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


@frappe.whitelist()
def knowledge_search(
	query: str,
	knowledge_source: Optional[str] = None,
	knowledge_sources: Optional[List[str]] = None,
	top_k: int = 5,
	filters: Optional[Dict[str, Any]] = None,
	ignore_permissions: bool = False,
	min_score: Optional[float] = None,
	threshold_mode: Optional[str] = None,
	agent_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
	"""Whitelisted search API; Knowledge Source read permission is always enforced.

	``min_score`` / ``threshold_mode`` (``raw`` | ``normalized``) override each source's
	``default_min_score`` / ``score_threshold_mode``.

	``ignore_permissions`` is accepted for backwards compatibility only and is ignored
	(deprecated; scheduled for removal in the next release). There is no permission
	bypass in this module: in-process callers never passed it.
	"""
	if ignore_permissions:
		frappe.logger("huf.knowledge").warning(
			"knowledge_search: ignore_permissions is deprecated and ignored; permissions are enforced"
		)
	return knowledge_search_detailed(
		query, knowledge_source, knowledge_sources, top_k, filters, min_score, threshold_mode, agent_name
	)["results"]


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
	"""Like ``knowledge_search`` but also reports what the score threshold excluded.

	Returns ``{"results", "excluded", "best_excluded"}`` where ``excluded`` counts hits
	dropped by the threshold and ``best_excluded`` is the best dropped hit's
	``{"score", "norm_score", "score_kind", "mode"}`` (or ``None``).
	"""
	from huf.ai.observability.redact import content_hash
	from huf.ai.observability.spans import recorded_span

	names = [knowledge_source] if knowledge_source else list(knowledge_sources or [])
	attrs = {"sources": names[:20], "top_k": top_k, "query_len": len(query or ""),
		"query_hash": content_hash(query or "")}
	with recorded_span("knowledge_retrieval", "knowledge_search", attrs) as span:
		out = _knowledge_search(
			query, knowledge_source, knowledge_sources, top_k, filters, min_score, threshold_mode, agent_name
		)
		results = out["results"]
		span.set_attr("result_count", len(results))
		span.set_attr("top_score", max((r.get("score") or 0 for r in results), default=None))
		span.set_attr("excluded_count", out["excluded"])
		span.set_attr("rerank_applied", bool((out.get("rerank") or {}).get("applied")))
		# Side channel for callers that go through ``knowledge_search`` (list contract).
		frappe.local.knowledge_search_stats = {
			"excluded": out["excluded"], "best_excluded": out["best_excluded"]
		}
		return out


def _knowledge_search(
	query: str,
	knowledge_source: Optional[str] = None,
	knowledge_sources: Optional[List[str]] = None,
	top_k: int = 5,
	filters: Optional[Dict[str, Any]] = None,
	min_score: Optional[float] = None,
	threshold_mode: Optional[str] = None,
	agent_name: Optional[str] = None,
) -> Dict[str, Any]:
	"""Search for relevant knowledge chunks (the main retrieval contract used by agents).

	Each result carries ``score`` (raw, backend-native), ``score_kind`` and ``norm_score``
	(0..1 or None). Raw scores of different kinds are never compared with each other.
	"""
	empty = {"results": [], "excluded": 0, "best_excluded": None, "rerank": None}
	if not query or not query.strip():
		return empty

	if knowledge_source:
		sources = [knowledge_source]
	elif knowledge_sources:
		sources = knowledge_sources
	else:
		frappe.throw(_("Either knowledge_source or knowledge_sources is required"))

	rerank_config = _resolve_rerank(sources, agent_name)
	fetch_k = max(top_k, rerank_config.candidates) if rerank_config.enabled else top_k

	per_source: Dict[str, List[Dict[str, Any]]] = {}
	expandable: set = set()
	expand_overrides = _agent_expand_overrides(agent_name)
	excluded = 0
	best_excluded = None

	access_cache: Dict[str, bool] = {}

	def _can_read_image(input_name: str) -> bool:
		if input_name not in access_cache:
			from .api.images import can_read_image

			access_cache[input_name] = can_read_image(input_name)
		return access_cache[input_name]

	for source_name in sources:
		try:
			source = frappe.get_doc("Knowledge Source", source_name)

			if source.status != "Ready":
				continue

			if source.disabled:
				continue

			if not frappe.has_permission("Knowledge Source", "read", source_name):
				continue

			config = _build_backend_config(source)
			backend_class = get_backend(source.knowledge_type)
			backend = backend_class()
			backend.initialize(source_name, config)

			results = backend.search(query, top_k=fetch_k, filters=filters)
			apply_normalization(results, score_kind_for(source.knowledge_type, config, backend_class))

			mode = resolve_threshold_mode(threshold_mode or getattr(source, "score_threshold_mode", None))
			floor = min_score if min_score is not None else getattr(source, "default_min_score", None)

			rows = []
			for result in results:
				item = {
					"text": result.text,
					"title": result.title,
					"score": result.score,
					"score_kind": result.score_kind,
					"norm_score": result.norm_score,
					"chunk_id": result.chunk_id,
					"source": source_name,
					"metadata": result.metadata,
					"ref": _chunk_ref(result),
				}
				if getattr(source, "index_images", 0):
					item["images"] = images_for_result(result.metadata, _can_read_image)
				if passes_threshold(item, floor, mode):
					rows.append(item)
				else:
					excluded += 1
					key = "norm_score" if mode == "normalized" else "score"
					if best_excluded is None or (item[key] or 0) > (best_excluded[key] or 0):
						best_excluded = {
							"score": item["score"],
							"norm_score": item["norm_score"],
							"score_kind": item["score_kind"],
							"mode": mode,
						}
			rows = collapse_question_hits(rows)
			per_source[source_name] = rows
			if expand_parents_enabled(getattr(source, "chunking_strategy", None), expand_overrides.get(source_name)):
				expandable.add(source_name)

		except (frappe.DoesNotExistError, frappe.ValidationError):
			continue

		except Exception:
			frappe.log_error(title=frappe.get_traceback(), message=f"Knowledge search error for {source_name}")
			continue

	if not rerank_config.enabled:
		return {
			"results": _apply_parent_expansion(order_results(per_source, top_k), expandable),
			"excluded": excluded,
			"best_excluded": best_excluded,
			"rerank": None,
		}

	# Rerank once, after the cross-source merge.
	merged = order_results(per_source, fetch_k)
	reranked = _run_rerank(query, merged, rerank_config, top_k)
	return {
		"results": _apply_parent_expansion(reranked["items"], expandable),
		"excluded": excluded + reranked["dropped"],
		"best_excluded": best_excluded,
		"rerank": reranked["info"],
	}


def get_mandatory_knowledge(agent_name: str) -> List[Dict[str, Any]]:
	"""
	Get mandatory knowledge sources for an agent.
	
	Returns list of knowledge source configurations with mode='Mandatory'.
	"""
	agent = frappe.get_doc("Agent", agent_name)
	
	mandatory_sources = []
	for ak in agent.get("agent_knowledge", []):
		if ak.mode == "Mandatory":
			mandatory_sources.append({
				"knowledge_source": ak.knowledge_source,
				"priority": ak.priority or 0,
				"max_chunks": ak.max_chunks or 5,
				"token_budget": ak.token_budget or 2000,
			})
	
	# Sort by priority (higher first)
	mandatory_sources.sort(key=lambda x: x["priority"], reverse=True)
	
	return mandatory_sources


def get_optional_knowledge(agent_name: str) -> List[Dict[str, Any]]:
	"""
	Get optional knowledge sources for an agent.
	
	Returns list of knowledge source configurations with mode='Optional'.
	"""
	agent = frappe.get_doc("Agent", agent_name)
	
	optional_sources = []
	for ak in agent.get("agent_knowledge", []):
		if ak.mode == "Optional":
			optional_sources.append({
				"knowledge_source": ak.knowledge_source,
				"priority": ak.priority or 0,
				"max_chunks": ak.max_chunks or 5,
				"token_budget": ak.token_budget or 2000,
			})
	
	return optional_sources
