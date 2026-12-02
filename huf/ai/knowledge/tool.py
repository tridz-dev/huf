"""Knowledge search tool for agent use."""

import json
from typing import Optional

import frappe

from huf.ai.gateways.safety import CITATION_RULE, untrusted_preamble, wrap_untrusted
from .filters import FilterSpec, InvalidFilterError, UnsupportedFilterError, check_supported
from .retriever import knowledge_search, get_search_diagnostics


def _get_allowed_knowledge_sources(agent_name: str) -> list[str]:
	"""Return all agent-level and skill-attached knowledge sources."""
	allowed_sources = []
	seen = set()

	try:
		agent = frappe.get_doc("Agent", agent_name)
		for ak in agent.get("agent_knowledge", []):
			name = ak.knowledge_source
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

	return allowed_sources


def _format_available_knowledge_sources(agent_name: str) -> list[str]:
	available_sources = []

	try:
		agent = frappe.get_doc("Agent", agent_name)
		for ak in agent.get("agent_knowledge", []):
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


def create_knowledge_search_tool(agent_name: str) -> Optional[dict]:
	"""
	Create a knowledge_search tool definition for an agent.

	This tool allows agents to search knowledge sources.
	"""
	allowed_sources = _get_allowed_knowledge_sources(agent_name)

	if not allowed_sources:
		return None

	available_sources = _format_available_knowledge_sources(agent_name)

	# Build tool definition
	return {
		"tool_name": "knowledge_search",
		"description": f"""Search the agent's knowledge base for relevant information.

Available knowledge sources: {', '.join(available_sources)}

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
				"description": (
					"Optional metadata filters. Simple form: {\"author\": \"safwan\"} (all keys must equal). "
					"Typed form: {\"and\": [{\"field\": \"year\", \"op\": \"gte\", \"value\": 2024}, "
					"{\"not\": {\"field\": \"status\", \"op\": \"eq\", \"value\": \"draft\"}}]}. "
					"Operators: eq, ne, in, nin, gt, gte, lt, lte, between ([lo, hi]), exists (bool), contains (substring). "
					"Combine with and / or / not (max depth 4, 50 conditions). Not every backend supports every operator; "
					"unsupported filters return an error."
				),
			},
		],
	}


def _unsupported_filter_message(spec, source_names):
	"""Return an error string when any target source's backend cannot honour ``spec``."""
	import frappe

	from huf.ai.knowledge.backends import get_backend

	for name in source_names:
		try:
			ktype = frappe.db.get_value("Knowledge Source", name, "knowledge_type")
			if not ktype:
				continue
			backend = get_backend(ktype)()
			check_supported(spec, backend.filter_capabilities(), ktype)
		except UnsupportedFilterError as e:
			return f"The filter is not supported for knowledge source '{name}': {e}"
		except Exception:
			continue
	return None


def _schema_filter_message(spec, source_names):
	"""Error string when ``spec`` violates the metadata schema of a target source.

	Only sources with a schema and ``enforce_schema`` set are checked; others keep
	free-form filters.
	"""
	from huf.ai.knowledge.api.metadata import get_schema
	from huf.ai.knowledge.metadata_schema import MetadataSchemaError, validate_filter

	for name in source_names:
		schema, enforce = get_schema(name)
		if not schema or not enforce:
			continue
		try:
			validate_filter(spec, schema)
		except MetadataSchemaError as e:
			return f"The filter does not match the metadata schema of '{name}': {e}"
	return None


def format_below_threshold_message(excluded: int, best: Optional[dict]) -> str:
	"""Explicit no-result response when every hit fell below the score threshold.

	The weak chunks themselves are deliberately not returned to the model.
	"""
	msg = (
		f"No sufficiently relevant results found; {excluded} result(s) were below the "
		"relevance threshold and were withheld. Do not answer from this search; tell the "
		"user the knowledge base has no relevant information, or try a different query."
	)
	if best:
		if best.get("mode") == "normalized" and best.get("norm_score") is not None:
			msg += f"\nBest score: {best['norm_score']:.3f} (normalized"
			if best.get("score_kind") == "bm25":
				msg += ", approximate, relative to this query"
			msg += ")"
		elif best.get("score") is not None:
			msg += f"\nBest score: {best['score']:.3f} (raw)"
	return msg


def format_image_lines(images, source) -> list[str]:
	"""``Image: ...`` lines for a result; captions are untrusted and wrapped."""
	lines = []
	for img in images or []:
		caption = wrap_untrusted(img.get("caption"), source, title=img.get("file"), kind="image-caption")
		page = f", page {img['page']}" if img.get("page") else ""
		lines.append(f"Image: {img.get('file') or 'image'}{page} ({img.get('url')})")
		lines.append(caption)
	return lines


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
		try:
			spec = FilterSpec.parse(filters)
		except InvalidFilterError as e:
			return f"Error: invalid filters: {e}"
		if isinstance(filters, str):
			filters = json.loads(filters) if filters.strip() else None
		if not spec.is_empty:
			unsupported = _unsupported_filter_message(spec, target_sources)
			if unsupported:
				return f"Error: {unsupported}"
			schema_error = _schema_filter_message(spec, target_sources)
			if schema_error:
				return f"Error: {schema_error}"

		frappe.local.knowledge_search_stats = None
		results = knowledge_search(
			query=query,
			knowledge_sources=target_sources,
			top_k=top_k,
			filters=filters,
			agent_name=agent_name,
		)

		if not results:
			stats = getattr(frappe.local, "knowledge_search_stats", None) or {}
			if stats.get("excluded"):
				return format_below_threshold_message(stats["excluded"], stats.get("best_excluded"))
			if knowledge_source:
				msg = f"No relevant results found for your query in '{knowledge_source}'."
			else:
				msg = f"No relevant results found for your query across sources: {', '.join(target_sources)}."
			diagnostics = get_search_diagnostics(target_sources)
			if diagnostics:
				diag = diagnostics[0]
				if diag.get("reason"):
					msg += f"\n\nDiagnostic: {diag['reason']}"
					if diag.get("status"):
						msg += f" (current status: {diag['status']})"
			return msg

		# Format results
		output = []
		if knowledge_source:
			output.append(f"Search results from '{knowledge_source}':")
		else:
			output.append(f"Search results across sources: {', '.join(target_sources)}")
		output.append(untrusted_preamble() + " " + CITATION_RULE)
		output.append("")

		for i, result in enumerate(results, 1):
			output.append(f"## Result {i}")
			output.append(f"Score: {result['score']:.3f}")
			output.append(
				wrap_untrusted(
					result["text"],
					result["source"],
					title=result.get("title") or "Untitled",
					ref=result.get("ref"),
				)
			)
			output.extend(format_image_lines(result.get("images"), result["source"]))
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
		"description": (
			"List all knowledge sources available to this agent, with the metadata fields, types, "
			"operators and values that can be used in knowledge_search filters."
		),
		"parameters": [],
	}


def _metadata_sections(source_names: list[str]) -> str:
	"""Filterable field listing for sources that declare a metadata schema."""
	from huf.ai.knowledge.api.metadata import describe_for_agent

	parts = []
	for name in source_names:
		try:
			text = describe_for_agent(name)
		except Exception:
			continue
		if text:
			parts.append(f"\n\n{name}\n{text}")
	return "".join(parts)


def handle_get_knowledge_sources(agent_name: str) -> str:
	"""
	Handle get_knowledge_sources tool call.
	"""
	try:
		agent = frappe.get_doc("Agent", agent_name)
		sources = []

		for ak in agent.get("agent_knowledge", []):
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

		output = "Available Knowledge Sources:\n" + "\n".join(sources)
		output += _metadata_sections(_get_allowed_knowledge_sources(agent_name))
		return output

	except Exception as e:
		return f"Error retrieving knowledge sources: {str(e)}"
