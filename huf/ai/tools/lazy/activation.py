"""Make tools callable in the same run that called ``load_tools``.

The provider loop builds its tool list before the first round. ``attach_lazy_loader`` puts a loader on
the SDK agent, and the loop calls ``activate_loaded_tools`` after each tool call, so a loaded tool is
usable by the next call.
"""

import json
import re

import frappe

from huf.ai.tools.lazy.state import DISCOVERY_TOOL_NAMES, run_allowlist


def attach_lazy_loader(manager, agent):
	"""Give ``agent`` a loader when its Agent doc uses lazy tools. Returns ``agent``."""
	if getattr(manager.agent_doc, "enable_lazy_tools", False):
		agent.huf_lazy_loader = lambda names: _build_tools(manager, names)
	return agent


def _build_tools(manager, names: set) -> list:
	"""Build the named tools through the normal assembly, so permission checks and gates still apply."""
	from huf.ai.runtime.idempotency import wrap_tools
	from huf.ai.sdk_tools import create_agent_tools
	from huf.ai.tools.lazy.mcp import agent_mcp_tools

	# A runtime tool name is the sanitised form of its Agent Tool Function name.
	wanted = (names | {re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:128] for name in names}) - DISCOVERY_TOOL_NAMES
	native = create_agent_tools(
		manager.agent_doc,
		model_name=manager.effective_model,
		conversation_id=manager.conversation_id,
		agent_name=manager.agent_doc.name,
		agent_run_id=manager.agent_run_id,
		request_text=manager.request_text,
		desktop_ctx=manager.desktop_ctx,
		lazy_loaded_names=names,
	)
	found = {tool.name: tool for tool in native if tool.name in wanted}
	manager.tool_sources.update(manager._classify_agent_tool_sources(list(found)))
	for tool in agent_mcp_tools(manager.agent_doc):
		if tool.name in wanted:
			found[tool.name] = tool
			manager.tool_sources[tool.name] = "mcp"

	allowed = run_allowlist()
	return wrap_tools([tool for tool in found.values() if allowed is None or tool.name in allowed])


def _accepted_names(result) -> set:
	try:
		payload = json.loads(result) if isinstance(result, str) else result
		return {entry["tool_name"] for entry in payload["accepted"]}
	except (ValueError, TypeError, KeyError):
		return set()


def activate_loaded_tools(agent, tool_name: str, result, tools):
	"""Return the tool schemas for the next model call.

	``tools`` comes back unchanged unless this call was a ``load_tools`` that unlocked something.
	Tools already present keep their position, so the start of the schema list stays stable.
	"""
	loader = getattr(agent, "huf_lazy_loader", None) if tool_name == "load_tools" else None
	names = _accepted_names(result) if loader and tools else set()
	if not names:
		return tools
	try:
		loaded = loader(names)
	except Exception:
		frappe.log_error(title="Lazy Tool Activation Error", message=frappe.get_traceback())
		return tools

	from huf.ai.tools.serializer import serialize_tools

	position = {tool.name: index for index, tool in enumerate(agent.tools)}
	for tool in loaded:
		if tool.name in position:
			agent.tools[position[tool.name]] = tool
		else:
			agent.tools.append(tool)
	return serialize_tools(agent.tools)
