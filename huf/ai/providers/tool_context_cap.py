"""Per-tool in-context result caps for the LLM tool loop (Track-Item: STUB-E2E)."""

from huf.ai.tools.lazy.state import DISCOVERY_TOOL_NAMES

KNOWLEDGE_TOOL_NAMES = frozenset({"knowledge_search_tool", "knowledge_search"})
# A cut-off tool list or schema makes the model guess names and arguments.
DISCOVERY_CONTEXT_CHARS = 24000


def cap_for_tool(agent_doc, tool_name, max_context_chars: int) -> int:
	"""Per-tool in-context cap. Knowledge search results get the agent's knowledge budget.

	The generic 2000-character cap kept only the first retrieved chunk, while every returned chunk
	already had a citation number reserved, so ``[2]``..``[n]`` pointed at text the model never saw.
	``max_knowledge_tokens`` (about 4 characters per token) is the setting meant for that budget.
	"""
	if tool_name in DISCOVERY_TOOL_NAMES:
		return max(max_context_chars, DISCOVERY_CONTEXT_CHARS)
	if tool_name not in KNOWLEDGE_TOOL_NAMES:
		return max_context_chars
	try:
		tokens = int(getattr(agent_doc, "max_knowledge_tokens", 0) or 0)
	except (ValueError, TypeError):
		tokens = 0
	return max(max_context_chars, tokens * 4)
