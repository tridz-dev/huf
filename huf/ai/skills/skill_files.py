"""The runtime ``load_skill`` tool: instructions, prompts and supporting Skill Files.

Split out of ``huf.ai.skills.loader``, which re-exports both names. Lookups go through
the ``loader`` module at call time so the skill queries stay patchable there.
"""

from __future__ import annotations

from typing import Optional

from agents import FunctionTool

from huf.ai.skills.auto_load import (
	format_skill_content,
	format_skill_file,
	format_supporting_files_hint,
	is_injected_up_front,
	is_mcp_origin,
	mcp_origin_header,
	skill_file_paths,
)


def handle_load_skill(agent_name: str, skill_name: str = "", file: Optional[str] = None, **kwargs) -> str:
	"""Handler for the runtime load_skill tool.

	Without ``file`` it returns the skill's instructions and prompts plus a hint listing
	its supporting files. With ``file`` it returns that supporting file. Output for an
	MCP-origin skill opens with a provenance header and the untrusted-content note.
	"""
	from huf.ai.skills import loader

	wanted = (skill_name or "").strip()
	file = "" if file is None else str(file)
	for skill in loader.get_agent_skills(agent_name):
		if wanted not in (skill.skill_name, skill.name):
			continue
		if file.strip():
			body = format_skill_file(skill, file)
		else:
			bodies = [p["body"] for p in loader._skill_prompts(skill)]
			body = format_skill_content(skill, bodies)
			hint = format_supporting_files_hint(skill_file_paths(skill))
			if hint:
				body += "\n\n" + hint
		if is_mcp_origin(skill):
			return mcp_origin_header(skill) + "\n\n" + body
		return body
	return f"Skill '{wanted}' is not attached to this agent. Use list_skills to see available skills."


def create_load_skill_tool(agent_name: str) -> FunctionTool | None:
	"""Build a runtime load_skill tool when an attached skill is deferred or has supporting files.

	A skill injected up front (Mandatory or auto-loaded) still keeps its supporting files out of the
	prompt, so the tool is needed to read them whatever way the skill itself was injected.
	"""
	from huf.ai.skills import loader

	needed = any(
		not is_injected_up_front(skill, row) or skill_file_paths(skill)
		for skill, row in loader.get_agent_skill_entries(agent_name)
	)
	if not needed:
		return None

	# Lazy import to avoid circular dependency.
	from huf.ai.sdk_tools import create_function_tool

	return create_function_tool(
		name="load_skill",
		description=(
			"Load the instructions of a skill that is not already in your instructions, by "
			"skill name. A skill may list supporting files; pass file with one of those paths "
			"to read it, or a folder path to list the files under it."
		),
		tool_name="huf.ai.skills.loader.handle_load_skill",
		parameters={
			"type": "object",
			"properties": {
				"skill_name": {"type": "string", "description": "Name of the skill to load."},
				"file": {
					"type": "string",
					"description": "Optional path of a supporting file listed by the skill.",
				},
			},
			"required": ["skill_name"],
		},
		extra_args={"agent_name": agent_name},
	)
