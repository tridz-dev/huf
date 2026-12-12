"""RAG Filter decision binding applied to already-authorized retrieval results (PLAN.md section 3.8)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import frappe


def apply_rag_filter_decision(
	agent_doc: Any,
	chunks: List[Dict[str, Any]],
	user_query: str,
) -> tuple[List[Dict[str, Any]], Optional[str]]:
	"""Apply RAG Filter decision binding to authorized retrieval results.

	PLAN.md §3.8: Runs after retrieval but before injection. Enforce mode narrows
	the chunk set; Advise mode returns all chunks with a hint. No decision or Off
	mode returns all chunks unchanged.

	Args:
		agent_doc: The Agent document with decision_bindings.
		chunks: List of retrieved chunks (dicts with 'chunk_id', 'text', 'score', etc.).
		user_query: The user's search query (for decision policy context).

	Returns:
		Tuple of (filtered_chunks, hint_or_none).
	"""
	try:
		from huf.ai.decision.agent_surfaces import decide_for_surface
		from huf.ai.decision.types import DecisionOrigin, CandidateSource, Option
		from huf.ai.decision.rag import apply_rag_filter_decision
	except ImportError:
		# Decision runtime not available; proceed without filtering
		return chunks, None

	if not agent_doc or not chunks:
		return chunks, None

	try:
		# Build candidate Option objects from chunks (passage ids + titles)
		candidates = tuple(
			Option(chunk["chunk_id"], chunk.get("title", chunk["chunk_id"]))
			for chunk in chunks
		)

		# Get current agent run context for origin
		run_id = getattr(frappe.flags, "huf_current_agent_run_id", None) if hasattr(frappe, "flags") else None
		origin = DecisionOrigin(
			origin_type="Agent Run",
			agent=getattr(agent_doc, "name", None),
			agent_run=run_id,
		)

		# State for the decision policy: passage scores and metadata
		state = {
			"query": user_query,
			"passage_count": len(chunks),
			"scores": [chunk.get("score", 0) for chunk in chunks],
		}

		# Call the decision system
		decision = decide_for_surface(
			agent_doc,
			"RAG Filter",
			candidates,
			state,
			origin,
			candidate_source=CandidateSource.AUTHORIZED_KNOWLEDGE_CHUNKS,
			hint_kind="passages",
		)

		# Apply the decision result
		if decision is None:
			# Off mode or no binding
			return chunks, None

		# Filter or keep based on mode
		if decision.selected_ids is not None:
			# Enforce mode: narrow to selected ids
			selected_set = set(decision.selected_ids)
			filtered_chunks = [c for c in chunks if c["chunk_id"] in selected_set]
			return filtered_chunks, None

		# Advise mode: keep all chunks but return hint
		return chunks, decision.hint

	except Exception as e:
		# Log but do not fail; knowledge context is not critical
		frappe.log_error(
			title="RAG Filter decision error",
			message=str(e)
		)
		return chunks, None

