"""Build knowledge context for agent prompts."""

from typing import Any, Dict, List, Optional
import frappe

from .api.metadata import get_schema
from .retriever import _knowledge_search as knowledge_search  # internal entry, accepts agent/ignore_permissions
from .retriever import get_mandatory_knowledge
from .retrieval.query_filters import infer_filters
from huf.ai.decision.agent_surfaces.rag_filter import apply_rag_filter_decision as _apply_rag_filter_decision


def _auto_filter_settings(agent_name: str, source_name: str) -> tuple[bool, bool]:
	"""``(auto_filter, auto_filter_fallback)`` from the agent's Agent Knowledge row. Off by default.

	Never raises: a failed lookup means plain unfiltered retrieval, so it cannot hide a source's skip reason.
	"""
	try:
		from huf.ai.agent.draft.context import agent_rows

		row = next((r for r in agent_rows(agent_name, "agent_knowledge") if r.get("knowledge_source") == source_name), None)
	except Exception:  # noqa: BLE001 - optional feature; retrieval must go on without it
		return False, False
	if not row:
		return False, False
	return row.auto_filter in (1, True), row.auto_filter_fallback in (1, True)


def _infer_source_filters(agent_name: str, user_query: str, source_name: str) -> dict | None:
	"""Validated metadata filter for one source, or None. Never raises: failure means unfiltered."""
	try:
		agent = frappe.db.get_value("Agent", agent_name, ["provider", "model"], as_dict=True) or {}
		schema, _enforce = get_schema(source_name)
		if not schema or not agent.get("provider") or not agent.get("model"):
			return None
		inferred = infer_filters(user_query, schema, provider=agent["provider"], model=agent["model"])
	except Exception:  # noqa: BLE001 - inference failure must fall back to unfiltered retrieval
		frappe.log_error(title="Knowledge filter inference error", message=frappe.get_traceback())
		return None
	frappe.logger("huf.knowledge").info(
		f"Filter inference for {source_name}: applied={inferred.spec is not None} "
		f"confidence={inferred.confidence:.2f} dropped={len(inferred.dropped)}"
	)
	return inferred.spec
from .scope import MENTION_RE, parse_mentions


SKIP_REASONS = {
	"not_ready": "Not ready yet: its index is still building or failed.",
	"disabled": "This source is turned off.",
	"permission": "No permission to read this source.",
	"missing": "This source no longer exists.",
	"error": "Search failed, so this source was skipped.",
}


def build_knowledge_context(
	agent_name: str,
	user_query: str,
	max_tokens: int = 4000,
	agent_doc: Optional[Any] = None,
) -> Dict[str, Any]:
	"""
	Build knowledge context to inject into agent prompt.
	
	This is called for mandatory knowledge sources before agent execution.
	
	Args:
		agent_name: Name of the agent
		user_query: The user's query (used for search)
		max_tokens: Maximum tokens for knowledge context
	
	Returns:
		Dict with 'context_text', 'sources_used', 'chunks_used'
	"""
	mandatory_sources = get_mandatory_knowledge(agent_name)

	try:
		from huf.ai.skills.loader import get_mandatory_skill_knowledge
		mandatory_sources += get_mandatory_skill_knowledge(agent_name)
	except Exception:
		pass

	# A `#[Source]` mention limits this question to that source: only inject matching Mandatory ones.
	scope = parse_mentions(user_query)
	if scope:
		mandatory_sources = [s for s in mandatory_sources if s["knowledge_source"] in scope]
		user_query = MENTION_RE.sub("", user_query).strip() or user_query

	if not mandatory_sources:
		return {
			"context_text": "",
			"sources_used": [],
			"chunks_used": [],
		}
	
	all_chunks = []
	sources_used = []
	inferred_filters = []
	skipped_sources = []  # warn-and-skip: a failing Mandatory source never aborts the run
	
	for source_config in mandatory_sources:
		source_name = source_config["knowledge_source"]
		max_chunks = source_config["max_chunks"]
		
		try:
			# Honour the RUNNING user's permissions (same check as the tool path in
			# retriever.knowledge_search); never read on behalf of the agent owner.
			if not frappe.has_permission("Knowledge Source", "read", source_name):
				frappe.logger("huf").debug(
					f"Knowledge injection skipped: user {frappe.session.user} lacks read on {source_name}"
				)
				skipped_sources.append({"source": source_name, "reason": "No permission to read this source."})
				continue

			# Internal entry: the HTTP knowledge_search() takes no ignore_permissions/agent arguments, and calling it
			# with them raised a TypeError that was swallowed below, so every Mandatory source was silently skipped.
			not_searched = []
			auto_filter, auto_fallback = _auto_filter_settings(agent_name, source_name)
			spec = _infer_source_filters(agent_name, user_query, source_name) if auto_filter else None

			# The row's min_score / search_mode apply to injected context exactly as they do to the search tool.
			# A 0 floor cannot be told apart from an empty Float field, so 0 means "use the source default".
			row_search = {}
			if source_config.get("min_score"):
				row_search["min_score"] = float(source_config["min_score"])
			if source_config.get("search_mode"):
				row_search["mode"] = source_config["search_mode"]
			results = knowledge_search(
				query=user_query,
				knowledge_source=source_name,
				top_k=max_chunks,
				ignore_permissions=False,
				agent=agent_name,
				skipped_out=not_searched,
				**row_search,
				**({"filters": spec} if spec else {}),
			)
			fallback_used = False
			if spec and not results and auto_fallback and not not_searched:
				# Inferred filter matched nothing: retry unfiltered so a wrong guess cannot hide the answer.
				# A source that was not searched at all (not ready, no permission, ...) is reported, not retried.
				fallback_used = True
				results = knowledge_search(
					query=user_query,
					knowledge_source=source_name,
					top_k=max_chunks,
					ignore_permissions=False,
					agent=agent_name,
					skipped_out=not_searched,
					**row_search,
				)
			if auto_filter:
				inferred_filters.append({"source": source_name, "filters": spec, "fallback_used": fallback_used})
			for row in not_searched:
				skipped_sources.append({"source": row["source"], "reason": SKIP_REASONS.get(row["why"], SKIP_REASONS["error"])})

			if results:
				all_chunks.extend(results)
				sources_used.append(source_name)
				
		except Exception as e:
			frappe.log_error(title=frappe.get_traceback(), message=f"Knowledge context error for {source_name}")
			skipped_sources.append({"source": source_name, "reason": "Search failed, so this source was skipped."})
	
	if not all_chunks:
		return {
			"context_text": "",
			"sources_used": [],
			"chunks_used": [],
			"skipped_sources": skipped_sources,
		}

	# Apply RAG Filter decision (T8.02)
	all_chunks, rag_filter_hint = _apply_rag_filter_decision(agent_doc, all_chunks, user_query)
	
	# Build context text with source attribution
	from huf.ai.gateways.safety import CITATION_RULE, untrusted_preamble, wrap_untrusted

	context_parts = ["## Relevant Knowledge\n", untrusted_preamble() + " " + CITATION_RULE + "\n\n"]
	chunks_used = []
	estimated_tokens = 0
	
	for chunk in all_chunks:
		# Rough token estimation (4 chars per token)
		chunk_tokens = len(chunk["text"]) // 4
		
		if estimated_tokens + chunk_tokens > max_tokens:
			break
		
		context_parts.append(
			wrap_untrusted(
				chunk["text"],
				chunk.get("source"),
				title=chunk.get("title") or "Source",
				ref=chunk.get("ref"),
			)
		)
		context_parts.append("\n\n")
		
		chunks_used.append({
			"chunk_id": chunk["chunk_id"],
			"source": chunk["source"],
			"title": chunk.get("title"),
			"parent_id": (chunk.get("metadata") or {}).get("parent_id"),
		})
		
		# Parent-expanded hits carry parent text, so this counts the expanded length.
		estimated_tokens += chunk_tokens
	
	# Persist the injected passages with the same contract the search tool uses, so the Sources drawer works.
	from .citations import reserve_citations

	used_ids = {c["chunk_id"] for c in chunks_used}
	try:
		citations = reserve_citations([c for c in all_chunks if c["chunk_id"] in used_ids])
	except Exception:  # noqa: BLE001 - provenance is best effort; never abort the run for it
		citations = []

	result = {
		"context_text": "".join(context_parts),
		"sources_used": sources_used,
		"chunks_used": chunks_used,
		"citations": citations,
		"skipped_sources": skipped_sources,
		"rag_filter_hint": rag_filter_hint,
	}
	if inferred_filters:  # key only present when auto_filter ran, so default output is unchanged
		result["inferred_filters"] = inferred_filters
	return result


def inject_knowledge_context(
	prompt: str,
	knowledge_context: Dict[str, Any],
) -> str:
	"""
	Inject knowledge context into the agent prompt.

	Places knowledge before the user's message. If RAG Filter Advise mode produced
	a hint, it is included after the knowledge sections but before the user prompt.
	"""
	parts = []
	if knowledge_context.get("context_text"):
		parts.append(knowledge_context["context_text"])
	if knowledge_context.get("rag_filter_hint"):
		parts.append(f"## {knowledge_context['rag_filter_hint']}")
	if not parts:
		return prompt
	parts.append(prompt)
	return "\n---\n\n".join(parts)
