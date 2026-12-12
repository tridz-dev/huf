"""Per-tool in-context result caps for the LLM tool loop (Track-Item: STUB-E2E)."""

KNOWLEDGE_TOOL_NAMES = frozenset({"knowledge_search_tool", "knowledge_search"})


def cap_for_tool(agent_doc, tool_name, max_context_chars: int) -> int:
	"""Per-tool in-context cap. Knowledge search results get the agent's knowledge budget.

	The generic 2000-character cap kept only the first retrieved chunk, while every returned chunk
	already had a citation number reserved, so ``[2]``..``[n]`` pointed at text the model never saw.
	``max_knowledge_tokens`` (about 4 characters per token) is the setting meant for that budget.
	"""
	if tool_name not in KNOWLEDGE_TOOL_NAMES:
		return max_context_chars
	try:
		tokens = int(getattr(agent_doc, "max_knowledge_tokens", 0) or 0)
	except (ValueError, TypeError):
		tokens = 0
	return max(max_context_chars, tokens * 4)
