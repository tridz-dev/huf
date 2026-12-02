"""Knowledge search tool for agent use."""

import frappe
from typing import Optional

from huf.ai.knowledge.citations.prompt import CITE_INSTRUCTION, NO_COVERAGE, passage_label
from huf.ai.gateways.safety import CITATION_RULE, untrusted_preamble, wrap_untrusted
from .citations import MAX_PERSISTED, reserve_citations
from .scope import apply_scope, current_run_scope
from .retriever import _knowledge_search, get_search_diagnostics


def _get_allowed_knowledge_sources(agent_name: str) -> list[str]:
	"""Return all agent-level and skill-attached knowledge sources."""
	allowed_sources = []
	seen = set()

	try:
		agent = frappe.get_doc("Agent", agent_name)
		for ak in agent.get("agent_knowledge", []):
			name = ak.knowledge_source
			if not ak.get("enabled", 1):
				continue  # turned off: linked but not used
			if name and name not in seen:
				seen.add(name)
				allowed_sources.append(name)
	except Exception:
		pass

	try:
		from huf.ai.skills.loader import get_agent_skills

		for skill in get_agent_skills(agent_name):
			for sk in skill.get("skill_knowledge", []):
				name = getattr(sk, "knowledge_source", None)
				if name and name not in seen:
					seen.add(name)
					allowed_sources.append(name)
	except Exception:
		pass

	return apply_scope(allowed_sources)


def _format_available_knowledge_sources(agent_name: str) -> list[str]:
	available_sources = []

	try:
		agent = frappe.get_doc("Agent", agent_name)
		for ak in agent.get("agent_knowledge", []):
			if not ak.get("enabled", 1):
				continue
			available_sources.append(f"{ak.knowledge_source} ({ak.mode})")
	except Exception:
		pass

	try:
		from huf.ai.skills.loader import get_agent_skills

		for skill in get_agent_skills(agent_name):
			for sk in skill.get("skill_knowledge", []):
				available_sources.append(
					f"{sk.knowledge_source} (Skill: {skill.skill_name}, {getattr(sk, 'mode', 'Mandatory')})"
				)
	except Exception:
		pass

	return available_sources


def _agent_search_settings(agent_name: str, sources: list[str]) -> tuple[dict, dict]:
	"""Per-source ``min_score`` / ``search_mode`` set on the agent's knowledge rows (the playground's Apply to agent)."""
	min_score, mode = {}, {}
	try:
		for ak in frappe.get_doc("Agent", agent_name).get("agent_knowledge", []):
			if ak.knowledge_source not in sources:
				continue
			if getattr(ak, "min_score", None):
				min_score[ak.knowledge_source] = float(ak.min_score)
			if getattr(ak, "search_mode", None):
				mode[ak.knowledge_source] = ak.search_mode
	except Exception:  # noqa: BLE001, S110
		pass
	return min_score, mode


def create_knowledge_search_tool(agent_name: str) -> Optional[dict]:
	"""
	Create a knowledge_search tool definition for an agent.

	This tool allows agents to search knowledge sources.
	"""
	allowed_sources = _get_allowed_knowledge_sources(agent_name)

	if not allowed_sources:
		return None

	available_sources = [
		a for a in _format_available_knowledge_sources(agent_name) if a.split(" (")[0] in allowed_sources
	]
	scoped = bool(current_run_scope())

	# Build tool definition
	return {
		"tool_name": "knowledge_search",
		"description": f"""Search the agent's knowledge base for relevant information.

Available knowledge sources: {', '.join(available_sources)}
{'The user limited this question to the sources above with a # mention; do not answer from anything else.' if scoped else ''}

Use this tool when you need to find specific information from the knowledge base.
Always cite the source when using information from search results.""",
		"parameters": [
			{
				"label": "Query",
				"fieldname": "query",
				"type": "string",
				"required": True,
				"description": "The search query to find relevant information",
			},
			{
				"label": "Knowledge Source",
				"fieldname": "knowledge_source",
				"type": "string",
				"required": False,
				"description": "Specific knowledge source to search. If omitted, searches all available sources.",
			},
			{
				"label": "Top K",
				"fieldname": "top_k",
				"type": "integer",
				"required": False,
				"description": "Maximum number of results to return (default: 5)",
			},
			{
				"label": "Filters",
				"fieldname": "filters",
				"type": "json",
				"required": False,
				"description": "Optional dictionary of metadata filters (e.g. {\"author\": \"safwan\"}). Keys can match columns or custom metadata fields.",
			},
		],
	}


def handle_knowledge_search(
	agent_name: str,
	query: str,
	knowledge_source: Optional[str] = None,
	top_k: int = 5,
	filters: Optional[dict] = None,
) -> str:
	"""
	Handle knowledge_search tool call from agent.

	Returns formatted search results.
	"""
	allowed_sources = _get_allowed_knowledge_sources(agent_name)

	if not allowed_sources:
		return "Error: No knowledge sources available for this agent."

	# Validate requested source
	if knowledge_source:
		if knowledge_source not in allowed_sources:
			return f"Error: Knowledge source '{knowledge_source}' is not available. Available sources: {', '.join(allowed_sources)}"
		target_sources = [knowledge_source]
	else:
		target_sources = allowed_sources

	# Perform search respecting the current user's permissions on the
	# Knowledge Source; the agent linkage alone is not sufficient to bypass
	# permission checks.
	try:
		if isinstance(filters, str):
			import json
			try:
				filters = json.loads(filters)
			except json.JSONDecodeError:
				filters = None

		min_score, mode = _agent_search_settings(agent_name, target_sources)
		search_errors: list = []
		results = _knowledge_search(
			errors_out=search_errors,
			query=query,
			knowledge_sources=target_sources,
			top_k=top_k,
			filters=filters,
			min_score=min_score,
			mode=mode,
			agent=agent_name,
		)

		if not results:
			if knowledge_source:
				msg = f"No relevant results found for your query in '{knowledge_source}'."
			else:
				msg = f"No relevant results found for your query across sources: {', '.join(target_sources)}."
			msg += "\n\n" + NO_COVERAGE
			diagnostics = get_search_diagnostics(target_sources, errored={e["source"]: e["reason"] for e in search_errors})
			if diagnostics:
				diag = diagnostics[0]
				if diag.get("reason"):
					msg += f"\n\nDiagnostic: {diag['reason']}"
					if diag.get("status"):
						msg += f" (current status: {diag['status']})"
			return msg

		# Structured citations: reserved atomically per run, so headings below always have a persisted source.
		citations = reserve_citations(results)
		if not citations:
			return (
				f"Citation limit reached: this run already returned {MAX_PERSISTED} numbered results. "
				"Answer from the results you already have instead of searching again."
			)
		results = results[: len(citations)]

		# Format results
		output = []
		if knowledge_source:
			output.append(f"Search results from '{knowledge_source}':")
		else:
			output.append(f"Search results across sources: {', '.join(target_sources)}")
		output.append(untrusted_preamble() + " " + CITATION_RULE)
		output.append(CITE_INSTRUCTION)
		output.append("")

		for citation, result in zip(citations, results, strict=False):
			output.append(f"## {passage_label(citation['n'], result.get('title'))}")
			output.append(f"Score: {result['score']:.3f}")
			output.append(
				wrap_untrusted(
					result["text"],
					result["source"],
					title=result.get("title") or "Untitled",
					ref=result.get("ref"),
				)
			)
			output.append("")
			output.append("---")
			output.append("")

		return "\n".join(output)

	except Exception as e:
		frappe.log_error(
			title="Knowledge Search Tool Error",
			message=f"Knowledge search tool error for sources {target_sources}: {e}",
		)
		return f"Error searching knowledge base: {str(e)}"


def create_get_knowledge_sources_tool(agent_name: str) -> Optional[dict]:
	"""
	Create a tool to list available knowledge sources.
	Returns None if the agent has no knowledge sources (tool should not be added).
	"""
	allowed_sources = _get_allowed_knowledge_sources(agent_name)
	if not allowed_sources:
		return None
	return {
		"tool_name": "get_knowledge_sources",
		"description": "List all knowledge sources available to this agent.",
		"parameters": [],
	}


def handle_get_knowledge_sources(agent_name: str) -> str:
	"""
	Handle get_knowledge_sources tool call.
	"""
	try:
		agent = frappe.get_doc("Agent", agent_name)
		sources = []

		for ak in agent.get("agent_knowledge", []):
			if not ak.get("enabled", 1):
				continue
			sources.append(f"- {ak.knowledge_source} (Mode: {ak.mode}, Priority: {ak.priority})")

		from huf.ai.skills.loader import get_agent_skills

		for skill in get_agent_skills(agent_name):
			for sk in skill.get("skill_knowledge", []):
				sources.append(
					f"- {sk.knowledge_source} (Skill: {skill.skill_name}, "
					f"Mode: {getattr(sk, 'mode', 'Mandatory')}, "
					f"Priority: {getattr(sk, 'priority', 0)})"
				)

		if not sources:
			return "No knowledge sources assigned to this agent."

		return "Available Knowledge Sources:\n" + "\n".join(sources)

	except Exception as e:
		return f"Error retrieving knowledge sources: {str(e)}"
