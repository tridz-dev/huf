"""Build knowledge context for agent prompts."""

from typing import List, Dict, Any
import frappe

from .retriever import _knowledge_search as knowledge_search  # internal entry, accepts agent/ignore_permissions
from .retriever import get_mandatory_knowledge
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
			results = knowledge_search(
				query=user_query,
				knowledge_source=source_name,
				top_k=max_chunks,
				ignore_permissions=False,
				agent=agent_name,
				skipped_out=not_searched,
			)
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
		})
		
		estimated_tokens += chunk_tokens
	
	# Persist the injected passages with the same contract the search tool uses, so the Sources drawer works.
	from .citations import reserve_citations

	used_ids = {c["chunk_id"] for c in chunks_used}
	try:
		citations = reserve_citations([c for c in all_chunks if c["chunk_id"] in used_ids])
	except Exception:  # noqa: BLE001 - provenance is best effort; never abort the run for it
		citations = []

	return {
		"context_text": "".join(context_parts),
		"sources_used": sources_used,
		"chunks_used": chunks_used,
		"citations": citations,
		"skipped_sources": skipped_sources,
	}


def inject_knowledge_context(
	prompt: str,
	knowledge_context: Dict[str, Any],
) -> str:
	"""
	Inject knowledge context into the agent prompt.
	
	Places knowledge before the user's message.
	"""
	if not knowledge_context.get("context_text"):
		return prompt
	
	context_text = knowledge_context["context_text"]
	
	# Insert context before the prompt
	return f"{context_text}\n---\n\n{prompt}"
