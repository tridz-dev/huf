"""System prompt section that lists the optional and required deferred skills.

Split out of ``huf.ai.skills.loader``, which re-exports ``get_optional_skills_preamble``.
Lookups go through the ``loader`` module at call time so they stay patchable there.

Non-MCP skills render as ``- name: description``. An MCP-origin skill renders as
``- name [MCP server 'label']: "<description>"`` (see ``auto_load.mcp_preamble_line``), and a
section that lists any of them also carries the untrusted-content note. The instructions
of an MCP skill never enter the prompt.
"""

from __future__ import annotations

from huf.ai.skills.auto_load import (
	is_injected_up_front,
	is_mcp_origin,
	mcp_preamble_line,
	mcp_preamble_note,
)


def get_optional_skills_preamble(agent_name: str) -> str:
	"""Return a system prompt section listing optional and required deferred skills."""
	from huf.ai.skills import loader

	optional_skills = []
	required_skills = []
	has_deferred = False
	required_has_mcp = False
	optional_has_mcp = False

	for skill, row in loader.get_agent_skill_entries(agent_name):
		injected = is_injected_up_front(skill, row)
		mcp = is_mcp_origin(skill)
		mandatory = (getattr(row, "mode", None) or "Mandatory") == "Mandatory"
		if mandatory and not mcp:
			continue
		if mcp:
			line = mcp_preamble_line(skill)
		else:
			line = f"- {skill.skill_name}: {getattr(skill, 'description', None) or ''}".strip()
		if mandatory:
			required_skills.append(line)
			required_has_mcp = required_has_mcp or mcp
			continue
		if not injected:
			has_deferred = True
			line += " (not loaded yet)"
		optional_skills.append(line)
		optional_has_mcp = optional_has_mcp or mcp

	if not optional_skills and not required_skills:
		return ""

	preamble = ""
	if required_skills:
		preamble += (
			"\n\nRequired skills: load before use. "
			"Call load_skill with the skill name before using the matching tools:\n"
			+ (mcp_preamble_note() + "\n" if required_has_mcp else "")
			+ "\n".join(required_skills)
		)
	if optional_skills:
		preamble += (
			"\n\nOptional skills available. "
			"Only use an optional skill when the user's request clearly matches its description:\n"
			+ (mcp_preamble_note() + "\n" if optional_has_mcp else "")
			+ "\n".join(optional_skills)
		)
	if has_deferred:
		preamble += (
			"\nSkills marked (not loaded yet) are not in your instructions. "
			"Call load_skill with the skill name to read one before using it."
		)
	return preamble
