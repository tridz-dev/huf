"""Runtime skill loader for the Huf Skills system.

This module turns Skill definitions attached to an Agent into concrete runtime
capabilities: FunctionTool instances, mandatory knowledge source configs,
MCP server names, and system prompt additions.

Skill Selection decision logic (T4.03) lives in ``huf.ai.skills.selection``.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import frappe
from agents import FunctionTool

from huf.ai.prompts.lineage import latest_row
from huf.ai.skills.auto_load import (
    format_skill_content,
    format_skill_file,
    format_supporting_files_hint,
    is_injected_up_front,
    is_mcp_origin,
    mcp_origin_header,
    mcp_origin_label,
    skill_file_paths,
)
from huf.ai.skills.selection import _DEFAULT_LATENCY_BUDGET_MS, _decide_skill_selection, skill_selection_extra_args  # noqa: F401  (re-exported)
from huf.ai.tools.types import _GUEST_DOCTYPE_PINNED_TYPES


# Map of standard tool types to their handler function paths.
# Mirrors the mapping in huf.ai.sdk_tools.create_agent_tools.
_STANDARD_TOOL_PATHS = {
    "Get List": "huf.ai.sdk_tools.handle_get_list",
    "Get Document": "huf.ai.sdk_tools.handle_get_document",
    "Update Document": "huf.ai.sdk_tools.handle_update_document",
    "Create Document": "huf.ai.sdk_tools.handle_create_document",
    "Delete Document": "huf.ai.sdk_tools.handle_delete_document",
    "Get Multiple Documents": "huf.ai.sdk_tools.handle_get_documents",
    "Create Multiple Documents": "huf.ai.sdk_tools.handle_create_documents",
    "Update Multiple Documents": "huf.ai.sdk_tools.handle_update_documents",
    "Delete Multiple Documents": "huf.ai.sdk_tools.handle_delete_documents",
    "Submit Document": "huf.ai.sdk_tools.handle_submit_document",
    "Cancel Document": "huf.ai.sdk_tools.handle_cancel_document",
    "Get Value": "huf.ai.sdk_tools.handle_get_value",
    "Set Value": "huf.ai.sdk_tools.handle_set_value",
    "Get Report Result": "huf.ai.sdk_tools.handle_get_report_result",
    "GET": "huf.ai.http_handler.handle_get_request",
    "POST": "huf.ai.http_handler.handle_post_request",
    "Run Agent": "huf.ai.sdk_tools.handle_run_agent",
    "Attach File to Document": "huf.ai.sdk_tools.handle_attach_file_to_document",
    "Get Conversation Data": "huf.ai.sdk_tools.handle_get_conversation_data",
    "Set Conversation Data": "huf.ai.sdk_tools.handle_set_conversation_data",
    "Load Conversation Data": "huf.ai.sdk_tools.handle_load_conversation_data",
}


def _skill_doctypes_exist() -> bool:
    """Return True if the Skill DocTypes have been installed."""
    try:
        return frappe.db.exists("DocType", "Skill") and frappe.db.exists("DocType", "Agent Skill")
    except Exception:
        return False


def get_agent_skill_entries(agent_name: str, mode: str | None = None):
    """Return (Skill doc, Agent Skill row) pairs attached to an agent.

    Only skills with status "Active" are returned.
    """
    if not _skill_doctypes_exist():
        return []

    try:
        agent = frappe.get_doc("Agent", agent_name)
    except Exception:
        return []

    entries = []
    for row in agent.get("agent_skill", []):
        if mode and getattr(row, "mode", None) != mode:
            continue
        try:
            skill = frappe.get_doc("Skill", row.skill)
            if getattr(skill, "status", "Active") != "Active":
                continue
            entries.append((skill, row))
        except Exception:
            continue

    return entries


def get_agent_skills(agent_name: str, mode: Optional[str] = None):
    """Return Skill docs attached to an agent, optionally filtered by mode.

    Only skills with status "Active" are returned.
    """
    return [skill for skill, _row in get_agent_skill_entries(agent_name, mode)]


def get_deferred_skills(agent_name: str):
    """Return Active skills attached to the agent that are not injected up front.

    That is Optional skills that stay deferred, plus every MCP-origin skill (also when
    Mandatory), since those only reach the model through ``load_skill``.
    """
    return [
        skill
        for skill, row in get_agent_skill_entries(agent_name)
        if not is_injected_up_front(skill, row)
    ]


def get_agent_skill_mcp_servers(agent_name: str) -> list[str]:
    """Return enabled MCP server names from all attached skills."""
    servers = []
    seen = set()

    for skill in get_agent_skills(agent_name):
        for row in skill.get("skill_mcp_servers", []):
            if not getattr(row, "enabled", 1):
                continue
            name = getattr(row, "mcp_server", None)
            if name and name not in seen:
                seen.add(name)
                servers.append(name)

    return servers


def _resolve_tool_function_path(tool_doc) -> Optional[str]:
    """Resolve the handler function path for an Agent Tool Function doc."""
    tool_type = tool_doc.types

    if tool_type in ("Custom Function", "App Provided"):
        return tool_doc.function_path or None

    if tool_type == "Client Side Tool":
        if not tool_doc.function_name:
            return None
        return "huf.ai.client_side_tool.client_side_function"

    return _STANDARD_TOOL_PATHS.get(tool_type)


def _build_tool_parameters(tool_doc) -> dict:
    """Build the parameter schema for a tool from its doc."""
    params = {}

    # Prefer the computed function definition, fall back to raw params JSON.
    raw = getattr(tool_doc, "function_definition", None) or getattr(tool_doc, "params", None)
    if raw:
        try:
            params = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except Exception:
            params = {}

    if not isinstance(params, dict):
        params = {}

    if "additionalProperties" in params:
        del params["additionalProperties"]

    return params


def _build_extra_args(tool_doc, skill_tool_row=None) -> dict:
    """Build extra arguments passed to the tool handler at runtime."""
    extra_args = {}
    tool_type = tool_doc.types

    if tool_type == "Attach File to Document" and tool_doc.reference_doctype:
        extra_args["reference_doctype"] = tool_doc.reference_doctype

    elif (
        tool_type
        in {
            "Get Document",
            "Get Multiple Documents",
            "Get List",
            "Create Document",
            "Create Multiple Documents",
            "Update Document",
            "Update Multiple Documents",
            "Delete Document",
            "Delete Multiple Documents",
        }
        and tool_doc.reference_doctype
    ):
        extra_args["reference_doctype"] = tool_doc.reference_doctype

    elif (
        tool_type in _GUEST_DOCTYPE_PINNED_TYPES
        and tool_doc.reference_doctype
        and frappe.session.user == "Guest"
    ):
        # Types this path does not pin for signed-in callers; a Guest call needs the pin.
        extra_args["reference_doctype"] = tool_doc.reference_doctype

    elif tool_type == "Client Side Tool" and tool_doc.function_name:
        extra_args["function_name"] = tool_doc.function_name

    elif tool_type == "Run Agent" and tool_doc.agent:
        extra_args["target_agent_name"] = tool_doc.agent

    return extra_args


def load_all_skill_tools(agent_doc, user: str) -> list[FunctionTool]:
    """Return FunctionTool instances from all tools declared by attached skills.

    Both Mandatory and Optional skills are loaded at agent construction time.
    Tools are filtered by the user's permissions.
    """
    tools: list[FunctionTool] = []

    # Lazy imports to avoid circular dependencies between sdk_tools and loader.
    from huf.ai.sdk_tools import create_function_tool
    from huf.ai.tools.registry import PermissionAwareToolRegistry

    if not _skill_doctypes_exist():
        return tools

    agent_name = getattr(agent_doc, "agent_name", None)
    if not agent_name:
        return tools

    seen_names: set[str] = set()

    for skill in get_agent_skills(agent_name):
        for skill_tool in skill.get("skill_tools", []):
            try:
                tool_doc = frappe.get_doc("Agent Tool Function", skill_tool.tool)
            except Exception:
                continue

            if not PermissionAwareToolRegistry._can_use_tool(tool_doc, user):
                continue

            function_path = _resolve_tool_function_path(tool_doc)
            if not function_path:
                continue

            name = tool_doc.tool_name
            if not name or name in seen_names:
                continue

            description = getattr(skill_tool, "description", None) or tool_doc.description or ""
            params = _build_tool_parameters(tool_doc)
            extra_args = _build_extra_args(tool_doc, skill_tool)

            try:
                tool = create_function_tool(
                    name=name,
                    description=description,
                    tool_name=function_path,
                    parameters=params,
                    extra_args=extra_args,
                    tool_type=tool_doc.types,
                    allowed_for_guest=bool(getattr(tool_doc, "allowed_for_guest", False)),
                )
            except Exception as e:
                frappe.log_error(
                    title="Skill Tool Loading Error",
                    message=f"Error creating skill tool '{name}' from skill '{skill.name}': {e!s}",
                )
                continue

            if tool:
                tools.append(tool)
                seen_names.add(name)

    return tools


def get_mandatory_skill_knowledge(agent_name: str) -> list[dict[str, Any]]:
    """Return mandatory knowledge source configs from attached skills.

    The returned dicts are compatible with huf.ai.knowledge.context_builder.build_knowledge_context.
    """
    sources = []
    seen: set[str] = set()

    for skill in get_agent_skills(agent_name):
        for row in skill.get("skill_knowledge", []):
            if getattr(row, "mode", "Mandatory") != "Mandatory":
                continue

            source_name = getattr(row, "knowledge_source", None)
            if not source_name or source_name in seen:
                continue

            seen.add(source_name)
            sources.append({
                "knowledge_source": source_name,
                "priority": getattr(row, "priority", 0) or 0,
                "max_chunks": getattr(row, "max_chunks", 5) or 5,
                "token_budget": getattr(row, "token_budget", 2000) or 2000,
            })

    # Sort by priority (higher first) to align with agent-level knowledge handling.
    sources.sort(key=lambda x: x["priority"], reverse=True)
    return sources


def get_skill_instructions(agent_name: str) -> str:
    """Concatenate instructions from attached skills that are injected up front."""
    parts = []

    for skill, row in get_agent_skill_entries(agent_name):
        if not is_injected_up_front(skill, row):
            continue
        instructions = getattr(skill, "instructions", None)
        if instructions and instructions.strip():
            parts.append(instructions.strip())

    if not parts:
        return ""

    return "\n\n".join(parts)


def get_skill_prompts(agent_name: str) -> list[dict[str, str]]:
    """Return prompt bodies from attached skills, tagged by usage.

    Only active Agent Prompt documents are included. Each entry contains:
    - ``usage``: "System" or "User"
    - ``body``: the prompt template body
    - ``skill``: the skill_name the prompt came from
    """
    prompts: list[dict[str, str]] = []

    if not frappe.db.exists("DocType", "Agent Prompt"):
        return prompts

    for skill, attachment in get_agent_skill_entries(agent_name):
        if not is_injected_up_front(skill, attachment):
            continue
        prompts.extend(_skill_prompts(skill))

    return prompts


def _skill_prompts(skill) -> list[dict[str, str]]:
    """Return the active prompt bodies declared by one skill."""
    prompts: list[dict[str, str]] = []
    for row in skill.get("skill_prompts", []):
        try:
            prompt_doc = frappe.get_doc("Agent Prompt", latest_row("Agent Prompt", row.prompt))
            if not getattr(prompt_doc, "is_active", 1):
                continue
            prompts.append(
                {
                    "usage": row.usage or "System",
                    "body": prompt_doc.prompt_body or "",
                    "skill": skill.skill_name,
                }
            )
        except Exception:
            continue
    return prompts


def _preamble_description(skill) -> str:
    """Return the description for the preamble; MCP text is flattened to one short line."""
    description = getattr(skill, "description", None) or ""
    if is_mcp_origin(skill):
        description = " ".join(description.split())[:300]
    return description


def get_optional_skills_preamble(agent_name: str) -> str:
    """Return a system prompt section listing optional and required deferred skills."""
    optional_skills = []
    required_skills = []
    has_deferred = False

    for skill, row in get_agent_skill_entries(agent_name):
        injected = is_injected_up_front(skill, row)
        mcp = is_mcp_origin(skill)
        mandatory = (getattr(row, "mode", None) or "Mandatory") == "Mandatory"
        if mandatory and not mcp:
            continue
        line = f"- {skill.skill_name}: {_preamble_description(skill)}".strip()
        if mcp:
            line += f" (from MCP server '{mcp_origin_label(skill)}')"
        if mandatory:
            required_skills.append(line)
            continue
        if not injected:
            has_deferred = True
            line += " (not loaded yet)"
        optional_skills.append(line)

    if not optional_skills and not required_skills:
        return ""

    preamble = ""
    if required_skills:
        preamble += (
            "\n\nRequired skills: load before use. "
            "Call load_skill with the skill name before using the matching tools:\n"
            + "\n".join(required_skills)
        )
    if optional_skills:
        preamble += (
            "\n\nOptional skills available. "
            "Only use an optional skill when the user's request clearly matches its description:\n"
            + "\n".join(optional_skills)
        )
    if has_deferred:
        preamble += (
            "\nSkills marked (not loaded yet) are not in your instructions. "
            "Call load_skill with the skill name to read one before using it."
        )
    return preamble


def handle_load_skill(agent_name: str, skill_name: str = "", file: Optional[str] = None, **kwargs) -> str:
    """Handler for the runtime load_skill tool.

    Without ``file`` it returns the skill's instructions and prompts plus a hint listing
    its supporting files. With ``file`` it returns that supporting file. Output for an
    MCP-origin skill opens with a provenance header and the untrusted-content note.
    """
    wanted = (skill_name or "").strip()
    file = "" if file is None else str(file)
    for skill in get_agent_skills(agent_name):
        if wanted not in (skill.skill_name, skill.name):
            continue
        if file.strip():
            body = format_skill_file(skill, file)
        else:
            bodies = [p["body"] for p in _skill_prompts(skill)]
            body = format_skill_content(skill, bodies)
            hint = format_supporting_files_hint(skill_file_paths(skill))
            if hint:
                body += "\n\n" + hint
        if is_mcp_origin(skill):
            return mcp_origin_header(skill) + "\n\n" + body
        return body
    return f"Skill '{wanted}' is not attached to this agent. Use list_skills to see available skills."


def create_load_skill_tool(agent_name: str) -> FunctionTool | None:
    """Build a runtime load_skill tool when the agent has skills not injected up front."""
    if not get_deferred_skills(agent_name):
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


def handle_list_skills(
    agent_name: str,
    skill_selection_ids: Optional[list[str]] = None,
    skill_selection_hint: Optional[str] = None,
    **kwargs,
) -> str:
    """Handler for the runtime list_skills tool.

    Enforce (``skill_selection_ids``) narrows the listing; Advise (``skill_selection_hint``)
    appends the hint. With neither, every attached skill is listed unchanged.
    """
    all_skills = get_agent_skills(agent_name)

    selected = all_skills
    if skill_selection_ids:
        wanted = set(skill_selection_ids)
        narrowed = [skill for skill in all_skills if skill.skill_name in wanted]
        if narrowed:
            selected = narrowed
        # else: an unresolvable narrowed set (e.g. a skill detached since selection)
        # falls back to the full list rather than reporting "no skills" (escape hatch).

    skills = []
    for skill in selected:
        description = getattr(skill, "description", None) or ""
        skills.append(f"- {skill.skill_name}: {description}".strip())

    if not skills:
        return "No skills are attached to this agent."

    output = "Skills available to this agent:\n" + "\n".join(skills)
    if skill_selection_hint:
        output += "\n\n" + skill_selection_hint
    return output


def create_list_skills_tool(
    agent_name: str,
    *,
    conversation_id: Optional[str] = None,
    agent_run_id: Optional[str] = None,
    request_text: Optional[str] = None,
) -> Optional[FunctionTool]:
    """Build a runtime list_skills tool for the given agent.

    Applies the Skill Selection decision (T4.03) once at build time; the result is baked into
    ``extra_args``. With no binding this is a no-op.
    """
    if not _skill_doctypes_exist():
        return None

    skills = get_agent_skills(agent_name)
    if not skills:
        return None

    # Lazy import to avoid circular dependency.
    from huf.ai.sdk_tools import create_function_tool

    extra_args = skill_selection_extra_args(agent_name, skills, conversation_id, agent_run_id, request_text, decide=_decide_skill_selection)

    try:
        return create_function_tool(
            name="list_skills",
            description="List all skills attached to this agent.",
            tool_name="huf.ai.skills.loader.handle_list_skills",
            parameters={"type": "object", "properties": {}, "required": []},
            extra_args=extra_args,
        )
    except Exception as e:
        frappe.log_error(
            title="Skill Tool Loading Error",
            message=f"Error creating list_skills tool for agent '{agent_name}': {e!s}",
        )
        return None
