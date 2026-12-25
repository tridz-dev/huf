"""Lazy tool discovery handlers.

Lets an agent with a large tool surface discover tools on demand instead of
having every tool's schema loaded into context up front: list_tool_groups ->
describe_tool_group -> load_tools, or search_tools -> load_tools directly.
"""

import json

import frappe

from huf.ai.tools.registry import PermissionAwareToolRegistry
from huf.ai.conversation_data_tools import _load_state
from huf.ai.graph.procedure_binding import (
    get_bound_procedures_for_agent,
    _tool_name_for as _procedure_tool_name,
)
from huf.ai.decision.agent_surfaces.tool_selection import _apply_tool_search_decision, _apply_tool_selection_decision
from huf.ai.tools.lazy.mcp import agent_mcp_tools
from huf.ai.tools.lazy.search import rank_tools
from huf.ai.tools.lazy.state import DISCOVERY_TOOL_NAMES, run_allowlist

logger = frappe.logger("huf")

# Bound Agent Procedures (T-31/T-34) are grouped separately from atomic tools -- they
# are not mixed into a "service"/provider_app group, they get their own named group so
# the model can tell "run one of these procedures" apart from "call this atomic tool."
PROCEDURE_GROUP_NAME = "Procedures"
# Flows bound as tools (T05-PR6) get their own group for the same reason.
FLOW_GROUP_NAME = "Flows"
# One group per MCP server, prefixed so it never merges with a native service of the same name.
MCP_GROUP_PREFIX = "MCP: "


def _resolve_agent_doc(kwargs):
    """Resolve the calling Agent doc the same way sdk_tools handlers do: via the
    ``agent_name`` injected into kwargs from the huf run context."""
    agent_name = kwargs.get("agent_name")
    if not agent_name:
        return None
    try:
        return frappe.get_cached_doc("Agent", agent_name)
    except (frappe.DoesNotExistError, frappe.ValidationError):
        return None


def _tool_group(tool_doc) -> str:
    return tool_doc.service or tool_doc.provider_app or "General"


def _summarize(description: str) -> str:
    if not description:
        return ""
    period_idx = description.find(". ")
    if period_idx != -1:
        return description[:period_idx + 1].strip()
    return description[:120].strip()


def _bound_procedures(agent):
    """Re-resolve the calling agent's bound procedures at read time.

    Always goes through ``get_bound_procedures_for_agent`` -- which itself re-checks
    ``is_read_only`` (I8) and re-applies the per-agent cap on every call -- rather than
    caching or trusting anything computed earlier in the conversation. Discovery can
    never see (let alone unlock) a binding that a permission check would reject; there
    is no separate procedure "index" that could drift from that check (I1).
    """
    agent_name = getattr(agent, "name", None)
    return get_bound_procedures_for_agent(agent_name)


def _bound_flows(agent):
    """Re-resolve the agent's bound, still-exposed, still-eligible flows at read time."""
    try:
        from huf.ai.flow.tool_exposure.flow_binding import get_bound_flows_for_agent

        return get_bound_flows_for_agent(getattr(agent, "name", None))
    except Exception as e:  # noqa: BLE001 - flow discovery never breaks tool discovery
        logger.debug(f"lazy discovery: flow tools unavailable: {e!s}")
        return []


def _flow_description(bound) -> str:
    return f"{bound.description} (Flow tool, binding {bound.binding_name})."


def _procedure_description(bound) -> str:
    return (
        f"Run the '{bound.procedure_name}' procedure (deterministic, read-only). "
        f"Bound via Agent Procedure Binding {bound.binding_name}."
    )


def _mcp_tools(agent):
    try:
        return agent_mcp_tools(agent)
    except Exception as e:  # noqa: BLE001 - an unavailable MCP setup never breaks tool discovery
        logger.warning(f"lazy discovery: MCP tools unavailable: {e!s}")
        return []


def _native_parameters(tool_doc) -> dict:
    try:
        return json.loads(tool_doc.params) if tool_doc.params else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _catalog(agent) -> list[dict]:
    """Every tool this agent may discover right now, in display order.

    Built fresh on each call from the same permission-filtered sources a run uses (attached tools,
    MCP servers, bound procedures and flows), so discovery can never show or unlock a tool the
    agent may not use. ``group_summary`` is the one-line text for the tool's group, and
    ``parameters`` is a callable because only ``load_tools`` needs the schema.
    """
    entries = {}

    def add(tool_name, service, description, group_summary, parameters):
        entries[tool_name] = {
            "tool_name": tool_name,
            "service": service,
            "description": description,
            "group_summary": group_summary,
            "parameters": parameters,
        }

    for tool_doc in PermissionAwareToolRegistry.get_allowed_tools(agent, frappe.session.user):
        description = tool_doc.description or ""
        add(tool_doc.tool_name, _tool_group(tool_doc), description, _summarize(description),
            lambda doc=tool_doc: _native_parameters(doc))

    for tool in _mcp_tools(agent):
        if tool.name in DISCOVERY_TOOL_NAMES:
            continue
        server = getattr(tool, "huf_mcp_server", None)
        summary = getattr(server, "description", None) or tool.description or ""
        entries.pop(tool.name, None)  # same precedence as a run: the MCP tool wins its name
        add(tool.name, f"{MCP_GROUP_PREFIX}{getattr(server, 'server_name', None) or 'Other'}",
            tool.description or "", _summarize(summary), lambda t=tool: t.params_json_schema)

    for bound in _bound_procedures(agent):
        description = _procedure_description(bound)
        add(_procedure_tool_name(bound), PROCEDURE_GROUP_NAME, description, description,
            lambda b=bound: b.input_schema)

    for bound in _bound_flows(agent):
        description = _flow_description(bound)
        add(bound.tool_name, FLOW_GROUP_NAME, description, description, lambda b=bound: b.input_schema)

    allowed = run_allowlist()
    return [entry for name, entry in entries.items() if allowed is None or name in allowed]


def _public(entry: dict, *fields) -> dict:
    return {field: entry[field] for field in fields}


def handle_list_tool_groups(**kwargs):
    """Group the calling agent's allowed tools by service (or provider_app/"General") or MCP server.

    Bound Agent Procedures (T-34) are advertised as one extra group,
    ``PROCEDURE_GROUP_NAME`` -- only the group name/summary/count, never the individual
    procedures' ``input_schema``, which is the entire point of lazy discovery: the full
    schema loads only via ``describe_tool_group``/``load_tools`` on demand.

    Tool Selection decision (T4.02): after permission filtering, consults any Tool Selection
    binding on the Agent in Shadow/Advise/Enforce mode. Enforce reranks/narrows the groups;
    Advise appends a labelled hint; Off/Shadow/errors return the full list unchanged.
    """
    agent = _resolve_agent_doc(kwargs)
    if not agent:
        return json.dumps([])

    groups = {}
    for entry in _catalog(agent):
        group = groups.setdefault(
            entry["service"], {"service": entry["service"], "tool_count": 0, "summary": ""}
        )
        group["tool_count"] += 1
        group["summary"] = group["summary"] or entry["group_summary"]
    result = list(groups.values())

    # Tool Selection decision binding (T4.02, PLAN.md §3.6)
    decision = _apply_tool_selection_decision(agent, result, kwargs)
    if decision:
        result = decision

    return json.dumps(result)


def handle_search_tools(query, limit=10, **kwargs):
    """Ranked keyword search over the tools the calling agent is permitted to use, MCP included.

    Tool Selection decision (T4.02): after permission filtering and search, consults any
    Tool Selection binding on the Agent in Shadow/Advise/Enforce mode. Enforce reranks/narrows
    the results; Advise appends a labelled hint; Off/Shadow/errors return the full list unchanged.
    """
    agent = _resolve_agent_doc(kwargs)
    if not agent:
        return json.dumps([])

    limit = int(limit) if limit else 10

    matches = [
        _public(entry, "tool_name", "service", "description")
        for entry in rank_tools(_catalog(agent), query, limit)
    ]

    # Tool Selection decision binding (T4.02, PLAN.md §3.6)
    decision = _apply_tool_search_decision(agent, matches, kwargs)
    if decision:
        matches = decision

    return json.dumps(matches)


def handle_describe_tool_group(service, **kwargs):
    """List every allowed tool in one group, as named by ``list_tool_groups``.

    ``service == PROCEDURE_GROUP_NAME`` is where a bound procedure's full
    ``input_schema`` first becomes visible to the caller (via a subsequent
    ``load_tools`` call) -- this is on-demand by design, never part of the initial
    ``list_tool_groups`` payload.
    """
    agent = _resolve_agent_doc(kwargs)
    if not agent:
        return json.dumps([])

    return json.dumps([
        _public(entry, "tool_name", "description")
        for entry in _catalog(agent)
        if entry["service"] == service
    ])


def _get_conversation_data(conversation_id):
    if not conversation_id:
        return {"version": 1, "scope": {}, "items": []}
    data_json = frappe.db.get_value("Agent Conversation", conversation_id, "conversation_data")
    return _load_state(data_json)


def _set_conversation_data(conversation_id, state):
    frappe.db.set_value(
        "Agent Conversation", conversation_id, "conversation_data",
        json.dumps(state, ensure_ascii=False, indent=2),
    )


def _get_lazy_tools_item(state):
    """Find (or create) the "_lazy_tools" entry in the items list.

    conversation_data stores values as {"items": [{"name", "value", ...}]}
    (see handle_get_conversation_data / handle_set_conversation_data) rather
    than as top-level keys, so this must update an items-list entry to stay
    visible to that same reader (huf.ai.tools.lazy.state.discovered_tool_names).
    """
    for item in state["items"]:
        if item.get("name") == "_lazy_tools":
            item.setdefault("value", {})
            return item
    item = {"name": "_lazy_tools", "value": {}}
    state["items"].append(item)
    return item


def handle_load_tools(tool_names, **kwargs):
    """Grant the requesting conversation access to previously-discovered tools.

    Re-validates permissions here (rather than trusting the model's request)
    because this is the actual permission boundary: it is what decides which
    tools the current run (huf.ai.tools.lazy.activation) and later turns of this
    conversation will build.
    """
    agent = _resolve_agent_doc(kwargs)
    if not agent:
        return json.dumps({"accepted": [], "rejected": tool_names if isinstance(tool_names, list) else []})

    if isinstance(tool_names, str):
        try:
            tool_names = json.loads(tool_names)
        except (json.JSONDecodeError, TypeError):
            tool_names = [tool_names]
    if not isinstance(tool_names, list):
        tool_names = []

    # Re-resolved here (I1): a name is accepted only if the agent may use that tool right now, not
    # because it appeared in some earlier discovery response.
    catalog = {entry["tool_name"]: entry for entry in _catalog(agent)}
    requested = list(dict.fromkeys(name for name in tool_names if isinstance(name, str)))
    accepted_names = [name for name in requested if name in catalog]
    rejected_names = [name for name in requested if name not in catalog]

    conversation_id = kwargs.get("conversation_id")
    if conversation_id and accepted_names:
        state = _get_conversation_data(conversation_id)
        item = _get_lazy_tools_item(state)
        discovered = item["value"].setdefault("discovered", [])
        for name in accepted_names:
            if name not in discovered:
                discovered.append(name)
        _set_conversation_data(conversation_id, state)

    accepted = [
        {**_public(catalog[name], "tool_name", "description"), "parameters": catalog[name]["parameters"]()}
        for name in accepted_names
    ]
    return json.dumps({"accepted": accepted, "rejected": rejected_names})
