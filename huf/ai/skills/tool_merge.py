"""Merge skill-attached tools into an agent's tool list without duplicate names."""

from __future__ import annotations


def merge_skill_tools(tools: list, skill_tools: list) -> list:
	"""Append ``skill_tools`` to ``tools`` (in place) and return it.

	Desktop-gated tools are skipped, and so is any name already present: an agent can attach a tool directly
	and via a skill, and duplicate names make Anthropic reject the request ("tools: Tool names must be unique").
	"""
	from huf.ai.tools._registry import DESKTOP_DYNAMIC_TOOL_PREFIXES, DESKTOP_TOOL_NAMES

	seen = {getattr(t, "name", None) for t in tools}
	for tool in skill_tools:
		name = getattr(tool, "name", "")
		if name in DESKTOP_TOOL_NAMES or str(name).startswith(DESKTOP_DYNAMIC_TOOL_PREFIXES) or name in seen:
			continue
		seen.add(name)
		tools.append(tool)
	return tools
