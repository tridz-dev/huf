"""MCP tools of an agent, and which of them a lazy agent is shown."""

from huf.ai.tools.lazy.state import DISCOVERY_TOOL_NAMES, discovered_tool_names


def agent_mcp_tools(agent_doc) -> list:
	"""Every MCP tool the agent can use: its own servers first, then those of its attached skills.

	Runs and discovery both build from this list, so a tool has the same (de-duplicated) name in both.
	"""
	from huf.ai.mcp_client import create_mcp_tools
	from huf.ai.remote_site.binding import filter_server_names
	from huf.ai.skills.loader import get_agent_skill_mcp_servers

	own = [row.mcp_server for row in getattr(agent_doc, "agent_mcp_server", None) or [] if getattr(row, "enabled", True)]
	from_skills = get_agent_skill_mcp_servers(getattr(agent_doc, "agent_name", None) or agent_doc.name)
	names = list(dict.fromkeys(name for name in filter_server_names(agent_doc, own + from_skills) if name))
	return create_mcp_tools(agent_doc, mcp_server_names=names) if names else []


def visible_mcp_tools(agent_doc, tools: list, run_context: dict | None) -> list:
	"""``tools`` unchanged for an eager agent; only the unlocked ones for a lazy agent.

	A server cannot replace the discovery tools of a lazy agent by using their names.
	"""
	if not getattr(agent_doc, "enable_lazy_tools", False):
		return tools
	unlocked = discovered_tool_names(run_context) - DISCOVERY_TOOL_NAMES
	return [tool for tool in tools if tool.name in unlocked]
