import asyncio
import copy
from huf.ai.conversation.title import _set_conversation_title_with_retry as _set_title_unchecked
import json
import random
import threading
import time
from types import SimpleNamespace

import frappe
import litellm
from agents import Agent, ModelSettings, OpenAIProvider, Runner, Tool, function_tool
from frappe import _
from huf.rate_limit_compat import compat_rate_limit
from frappe.utils import add_to_date, flt, now_datetime
from litellm import token_counter

from huf.ai.agent.run_stats import live_run_stats, mark_run_citations, resolve_cost_source
from huf.ai import guest_run, run_delivery
from huf.ai.agent.access import (
	TRIGGER_DIRECT_API,
	assert_agent_access,
	assert_native_execution,
	resolve_run_identity_and_authorize,
)
from huf.ai.agent.access import (
	check_agent_access as _check_agent_access,
)
from huf.ai.agent.agent_form_api import apply_draft_overrides
from huf.ai.conversation_manager import ConversationManager, safe_history_slice, safe_history_split
from huf.ai.knowledge.context_builder import build_knowledge_context, inject_knowledge_context
from huf.ai.agent.access import has_agent_run_capability
from huf.ai.model_metadata import resolve_model_context_window
from huf.ai.providers.errors import ProviderError, classify_status, redact_text
from huf.ai.providers.litellm import ProviderUnavailableError, _normalize_model_name
from huf.ai.run import RunProvider
from huf.ai.decision.model_routing import check_stream_spend
from huf.ai.run_budget import (
	AI_DISABLED,
	AIDisabled,
	RunBudget,
	RunBudgetExceeded,
	estimate_run_cost,
	get_current_budget,
	peek_current_budget,
	set_current_budget,
)
from huf.ai.run_control import touch_run_alive
from huf.ai.runtime.queues import enqueue_job
from huf.ai.tools.functions import (
	cancel_document,
	create_document,
	delete_document,
	get_document,
	get_list,
	submit_document,
	update_document,
)
from huf.ai.tools.serializer import serialize_tools
from huf.ai.transaction import safe_commit, transaction_checkpoint
from huf.ai.usage_extraction import extract_round_usage, normalise_usage_payload
from huf.permissions import has_capability

from huf.ai.agent.integration_parts.decision_guards import (
    compact_history,
    finish_blocked_run_stream,
    finish_blocked_run_sync,
    guard_output,
    input_blocked_message,
)
from huf.ai.agent.integration_parts.message_links import (  # noqa: F401  moved out of this module
    _history_without_pending_user_turn,
    _link_preexisting_user_message,
)
from huf.ai.agent.integration_parts.desktop_pin import (  # noqa: F401  moved out of this module
    _desktop_ctx_from_runtime_context,
    _desktop_runtime_context,
    _sign_run_desktop_pin,
)
from huf.ai.agent.integration_parts.runtime_hooks import (  # noqa: F401  moved out of this module
    _POOL_DEFERRED,
    _begin_run_attempt,
    _idempotency_stamp,
    _pool_for_agent,
    _sweep_runtime_pools,
    _tool_trace_fields,
    _trace_ids_for_new_run,
)


class _LazyLogger:
	"""Defer frappe.logger() until first use so test discovery can import this module."""

	def __getattr__(self, name):
		return getattr(frappe.logger("huf"), name)


logger = _LazyLogger()


def conversation_tools_enabled(conversation_id) -> bool:
    """Whether tools may be used in this conversation (``Agent Conversation.tools_enabled``).

    A missing conversation or an unset value (rows from before the field existed) means on.
    """
    if not conversation_id:
        return True
    value = frappe.db.get_value("Agent Conversation", conversation_id, "tools_enabled")
    return value is None or bool(value)


def model_override_requested(agent_doc, provider=None, model=None) -> bool:
    """True when ``provider``/``model`` ask for something other than the agent's configured model.

    Omitting a value, or passing the agent's own value, is not an override. In
    particular a caller that sends only ``model`` (no provider) with the agent's
    own model is not overriding anything.
    """
    model_differs = bool(model) and model != agent_doc.model
    provider_differs = bool(provider) and provider != agent_doc.provider
    return model_differs or provider_differs


def is_model_override_allowed(agent_doc, provider=None, model=None, user=None) -> bool:
    """Whether ``user`` may run ``agent_doc`` with this provider/model (ST-09.10).

    An empty allow-list means "only the agent's configured model is accepted":
    anything else needs the ``agent.model.override`` capability. A model that is
    on the agent's allow-list (matched on model, and on provider when one is
    given) is open to every user.
    """
    if not model_override_requested(agent_doc, provider, model):
        return True

    effective_model = model or agent_doc.model
    rows = frappe.get_all(
        "Agent Allowed Model",
        filters={"parent": agent_doc.name},
        fields=["provider", "model"],
    )
    for row in rows:
        if row.model == effective_model and (not provider or row.provider == provider):
            return True

    return bool(has_capability(user or frappe.session.user, "agent.model.override"))


def _resolve_effective_model(agent_doc, model=None, provider=None, route=False, **routing):
    """Resolve (provider_link, model_link, model_name); only route=True runs Model Routing."""
    from huf.ai.decision.model_routing import apply_model_routing

    model, provider = apply_model_routing(agent_doc, model, provider, route=route, **routing)
    effective_model = model if model else agent_doc.model
    if not effective_model:
        frappe.throw(_("Agent model is not configured"))

    if model and model != agent_doc.model:
        model_doc = frappe.get_cached_doc("AI Model", model)
        if not model_doc.provider:
            frappe.throw(
                _("AI Model '{0}' has no provider configured.").format(model),
                frappe.ValidationError,
            )
        effective_provider = provider if provider else model_doc.provider
        # If caller passed a provider that does not match the override model,
        # trust the model's own provider so the right API key/base URL is used.
        if provider and provider != model_doc.provider:
            frappe.logger("huf").warning(
                f"Provider mismatch for model override: requested {provider}, "
                f"model {model} belongs to {model_doc.provider}. Using {model_doc.provider}."
            )
            effective_provider = model_doc.provider
    else:
        effective_provider = provider if provider else agent_doc.provider

    if not effective_provider:
        frappe.throw(_("Provider is not configured"))

    from huf.huf.doctype.ai_model.ai_model import is_decision_only_model

    if is_decision_only_model(effective_model):
        frappe.throw(
            _("AI Model '{0}' only supports the Decision modality and cannot be used for chat/generation.").format(
                effective_model
            ),
            frappe.ValidationError,
        )

    model_name = frappe.get_cached_value("AI Model", effective_model, "model_name")
    if not model_name:
        frappe.throw(
            _("AI Model '{0}' has no model name configured.").format(effective_model),
            frappe.ValidationError,
        )

    return effective_provider, effective_model, model_name


class AgentManager:
    """Manages the creation and execution of agents."""

    # Class-level default so instances built without __init__ (tests) still work.
    desktop_ctx = None

    def __init__(self, agent_name, file_handler=None, provider_override=None, model_override=None, conversation_id=None, desktop_ctx=None, draft_overrides=None, agent_run_id=None, request_text=None):
        # Reuse the doc the run already built so loaders and the runner see the same rows.
        from huf.ai.agent.draft.context import current_draft_agent

        self.agent_doc = assert_native_execution(
            (
                current_draft_agent(agent_name) or apply_draft_overrides(frappe.get_doc("Agent", agent_name), draft_overrides)
                if draft_overrides
                else frappe.get_cached_doc("Agent", agent_name)
            )
        )
        self.conversation_id = conversation_id
        # Pinned Huf Desktop executor context (None for every non-desktop run).
        self.desktop_ctx = desktop_ctx
        # T4.13: current-turn context for the Selection decision surfaces (optional).
        self.agent_run_id = agent_run_id
        self.request_text = request_text
        (
            self.effective_provider,
            self.effective_model,
            self.effective_model_name,
        ) = _resolve_effective_model(
            self.agent_doc,
            model=model_override,
            provider=provider_override,
        )
        self.settings = frappe.get_cached_doc("AI Provider", self.effective_provider)
        self.provider_override = provider_override
        self.model_override = model_override
        # self.file_handler = file_handler
        self.tools = []
        # Maps tool name -> one of the five `tools_breakdown.by_source` origins
        # (user_configured | builtin_registry | internal_capability | knowledge |
        # mcp). Populated by _setup_tools() and read by compute_tools_breakdown()
        # at the two agent_integration call sites — see context_segments.py.
        self.tool_sources = {}
        # Populated by _setup_tools() when a tool-setup step raises; flushed
        # onto the Agent Run doc's `tool_setup_warnings` field by the callers
        # that create AgentManager after the run doc already exists.
        self.tool_setup_warnings = []
        self._setup_client()
        self._setup_tools()

    def _classify_agent_tool_sources(self, tool_names):
        """Classify tools produced by create_agent_tools() into source buckets.

        create_agent_tools() merges several origins into a single flat list
        with no surviving type tag: user-authored `Agent Tool Function`
        docs, tools seeded from the registry/app-discovery pipeline (synced
        via huf.ai.tools.registry.sync_discovered_tools, which stamps
        `types = "App Provided"` — see huf/ai/tools/registry.py), the
        always-on `ask_user` builder tool, and a handful of tools built
        directly in code with no backing `Agent Tool Function` doc at all
        (get_conversation_data/set_conversation_data/load_conversation_data,
        get_result_context). ask_user is itself seeded the same
        "App Provided" way but is explicitly an internal capability, not a
        registry integration, so it is special-cased ahead of the doc
        lookup.

        Tools with no backing doc are bucketed as internal_capability too:
        they are intrinsic to the agent runtime (not a user choice, not a
        registry integration), the same category ask_user and list_skills
        belong to.

        Classifies the whole batch in ONE query rather than one per tool:
        _setup_tools() runs on every agent run, and this is observability
        data, so it must not add a query per tool to a hot path.
        """
        sources = {}
        lookup_names = [name for name in tool_names if name and name != "ask_user"]

        types_by_name = {}
        if lookup_names:
            try:
                rows = frappe.get_all(
                    "Agent Tool Function",
                    filters={"tool_name": ["in", lookup_names]},
                    fields=["tool_name", "types"],
                    limit_page_length=0,
                )
                types_by_name = {row["tool_name"]: row.get("types") for row in rows}
            except Exception as e:
                # Classification is observability; never fail a run over it.
                logger.warning(f"Failed to classify tool sources: {e!s}")

        for tool_name in tool_names:
            if not tool_name:
                continue
            if tool_name == "ask_user":
                sources[tool_name] = "internal_capability"
                continue
            tool_type = types_by_name.get(tool_name)
            if tool_type == "App Provided":
                sources[tool_name] = "builtin_registry"
            elif tool_type:
                sources[tool_name] = "user_configured"
            else:
                sources[tool_name] = "internal_capability"

        return sources

    def _setup_tools(self):
        """Create SDK Tools from existing functions, skills, and MCP servers."""
        self.tools=[]
        self.tool_sources = {}

        # Per-conversation "tools off": the run is plain chat. Nothing callable is built
        # (agent tools, MCP, skills, knowledge, ask_user, desktop/client-side tools), so the
        # provider request carries no tools and none can be called.
        if not conversation_tools_enabled(self.conversation_id):
            return

        try:
            from huf.ai.sdk_tools import create_agent_tools
            agent_tools = create_agent_tools(
                self.agent_doc,
                model_name=self.effective_model,
                conversation_id=self.conversation_id,
                agent_name=self.agent_doc.name,
                agent_run_id=self.agent_run_id,
                request_text=self.request_text,
                desktop_ctx=self.desktop_ctx,
            )
            if agent_tools:
                self.tools.extend(agent_tools)
                self.tool_sources.update(
                    self._classify_agent_tool_sources(
                        [getattr(tool, "name", None) for tool in agent_tools]
                    )
                )
        except (ImportError, AttributeError, TypeError, ValueError, RuntimeError) as e:
            logger.warning(f"Failed to load agent tools: {e!s}")
            self.tool_setup_warnings.append(f"agent tools: {e!s}")

        # Merge skill MCP servers with agent-level MCP servers so attached
        # skills can contribute runtime tools without replacing direct tools.
        try:
            from huf.ai.mcp_client import create_mcp_tools
            from huf.ai.skills.loader import get_agent_skill_mcp_servers

            agent_mcp_servers = [
                row.mcp_server
                for row in getattr(self.agent_doc, "agent_mcp_server", [])
                if getattr(row, "enabled", True)
            ]
            skill_mcp_servers = get_agent_skill_mcp_servers(self.agent_doc.agent_name)

            merged_server_names = []
            seen_servers = set()
            for name in agent_mcp_servers + skill_mcp_servers:
                if name and name not in seen_servers:
                    seen_servers.add(name)
                    merged_server_names.append(name)

            if merged_server_names:
                merged_mcp_tools = create_mcp_tools(
                    self.agent_doc, mcp_server_names=merged_server_names
                )
                tool_map = {tool.name: tool for tool in self.tools}
                for tool in merged_mcp_tools:
                    tool_map[tool.name] = tool
                    # An MCP server tool always wins the source tag for its
                    # name, mirroring tool_map's own overwrite-by-name
                    # semantics immediately below.
                    self.tool_sources[tool.name] = "mcp"
                self.tools = list(tool_map.values())
        except Exception as e:
            logger.warning(f"Failed to load skill MCP tools: {e!s}")

        try:
            from huf.ai.skills.loader import create_list_skills_tool, create_load_skill_tool

            for skill_tool in (
                create_list_skills_tool(self.agent_doc.agent_name, conversation_id=self.conversation_id, agent_run_id=self.agent_run_id, request_text=self.request_text),
                create_load_skill_tool(self.agent_doc.agent_name),
            ):
                if skill_tool and skill_tool.name not in {t.name for t in self.tools}:
                    self.tools.append(skill_tool)
                    self.tool_sources[skill_tool.name] = "internal_capability"
        except Exception as e:
            logger.warning(f"Failed to load skills listing tool: {e!s}")

        # Add knowledge_search tool and get_knowledge_sources tool if agent has knowledge
        try:
            from agents import function_tool

            from huf.ai.knowledge.tool import (
            	create_get_knowledge_sources_tool,
            	create_knowledge_search_tool,
            	handle_get_knowledge_sources,
            	handle_knowledge_search,
            )

            # 1. Knowledge Search Tool
            knowledge_tool_def = create_knowledge_search_tool(self.agent_doc.agent_name)
            if knowledge_tool_def:
                @function_tool
                def knowledge_search_tool(query: str, knowledge_source: str = None, top_k: int = 5) -> str:
                    """Search the agent's knowledge base for relevant information."""
                    return handle_knowledge_search(
                        agent_name=self.agent_doc.agent_name,
                        query=query,
                        knowledge_source=knowledge_source,
                        top_k=top_k,
                    )
                self.tools.append(knowledge_search_tool)
                self.tool_sources[knowledge_search_tool.name] = "knowledge"

            # 2. Get Knowledge Sources Tool
            sources_tool_def = create_get_knowledge_sources_tool(self.agent_doc.agent_name)
            if sources_tool_def:
                @function_tool
                def get_knowledge_sources_tool() -> str:
                    """List all knowledge sources available to this agent."""
                    return handle_get_knowledge_sources(agent_name=self.agent_doc.agent_name)
                self.tools.append(get_knowledge_sources_tool)
                self.tool_sources[get_knowledge_sources_tool.name] = "knowledge"

        except (ImportError, AttributeError, TypeError, ValueError, RuntimeError) as e:
            logger.warning(f"Failed to load knowledge tools: {e!s}")
            self.tool_setup_warnings.append(f"knowledge tools: {e!s}")

        # `decide` tool (D9, Agent Tool surface): only with an enabled binding AND the kill switch on.
        try:
            from huf.ai.decision.decide_tool.tool import build_decide_tool, build_policy_tools

            decide_tools = [
                build_decide_tool(self.agent_doc, self.conversation_id, self.agent_run_id),
                *build_policy_tools(self.agent_doc, self.conversation_id, self.agent_run_id),
            ]
            for decide in decide_tools:
                if decide and decide.name not in {tool.name for tool in self.tools}:
                    self.tools.append(decide)
                    self.tool_sources[decide.name] = "internal_capability"
        except (ImportError, AttributeError, TypeError, ValueError, RuntimeError) as e:
            logger.warning(f"Failed to load decide tool: {e!s}")
            self.tool_setup_warnings.append(f"decide tool: {e!s}")

        # A caller handling untrusted content (Telegram secretary runs) restricts the run to an explicit
        # allow-list of tool names; an empty list means no tools at all.
        allowed = getattr(frappe.local, "huf_run_tool_allowlist", None)
        if allowed is not None:
            allowed = set(allowed)
            self.tools = [t for t in self.tools if getattr(t, "name", None) in allowed]
            self.tool_sources = {k: v for k, v in self.tool_sources.items() if k in allowed}

        # T01-PR4: idempotent replay of write/external calls on a retried attempt (flag-gated).
        from huf.ai.runtime.idempotency import wrap_tools

        wrap_tools(self.tools)

    def _setup_client(self):
        """Configure OpenAI provider from the AI Provider doc"""
        api_key = self.settings.get_password("api_key")
        if not api_key:
            frappe.throw(_("API key is not configured in AI Provider."))

        provider_kwargs = {"api_key": api_key, "use_responses": True}
        # Support local/custom OpenAI-compatible endpoints (e.g. Kimi Code API)
        if getattr(self.settings, "is_local_llm", False) and getattr(self.settings, "url", None):
            base_url = self.settings.url
            if getattr(self.settings, "port", None):
                base_url = f"{base_url.rstrip('/')}:{self.settings.port}"
            provider_kwargs["base_url"] = base_url

        self.provider = OpenAIProvider(**provider_kwargs)

        self.client = self.provider


    def create_tools(self) -> list[Tool]:

        tools = []

        # Tool for get_document
        @function_tool
        def get_document_tool(doctype: str, document_id: str) -> dict:
            """Get a single document with permissions check

            Args:
                doctype: The DocType name
                document_id: The document ID
            """
            return get_document(doctype, document_id)

        # Tool for create_document
        @function_tool
        def create_document_tool(doctype: str, data: dict) -> dict:
            """Create a new document in the database

            Args:
                doctype: The DocType name
                data: Document data as dictionary
            """
            tool = self._get_agent_tool(doctype)
            return create_document(doctype, data, tool)

        # Tool for update_document
        @function_tool
        def update_document_tool(document_id: str, data: dict, doctype: str) -> dict:
            """Update a document in the database

            Args:
                doctype: The DocType name
                document_id: The document ID
                data: Fields to update
            """
            tool = self._get_agent_tool(doctype)
            return update_document(doctype, document_id, data, tool)

        @function_tool
        def delete_document_tool(doctype: str, document_id: str) -> dict:
            """Delete a document from the database

            Args:
                doctype: The DocType name
                document_id: The document ID
            """
            return delete_document(doctype, document_id)

        # Tool for get_list
        @function_tool
        def search_documents(
            doctype: str, filters: dict | None = None, fields: list[str] | None = None, limit: int = 20
        ) -> list[dict]:
            """Search documents in the database

            Args:
                doctype: The DocType name
                filters: Optional filters dictionary
                fields: Optional list of fields to return
                limit: Maximum number of results
            """
            return get_list(doctype, filters, fields, limit)

        # Tool for submit_document
        @function_tool
        def submit_document_tool(doctype: str, document_id: str) -> dict:
            """Submit a document (for submittable DocTypes)

            Args:
                doctype: The DocType name
                document_id: The document ID
            """
            return submit_document(doctype, document_id)

        # Tool for cancel_document
        @function_tool
        def cancel_document_tool(doctype: str, document_id: str) -> dict:
            """Cancel a submitted document

            Args:
                doctype: The DocType name
                document_id: The document ID
            """
            return cancel_document(doctype, document_id)

        tools.extend(
            [
                get_document_tool,
                create_document_tool,
                update_document_tool,
                delete_document_tool,
                search_documents,
                submit_document_tool,
                cancel_document_tool
            ]
        )

        return tools or []


    def _get_agent_tool(self, doctype: str):
        for tool in self.agent_doc.agent_tool:
            tool_doc = frappe.get_doc("Agent Tool Function", tool.tool)
            if tool_doc.reference_doctype == doctype:
                return tool_doc
        return None


    def create_agent(self, memory_query: str = None, conversation_id: str = None) -> Agent:
        """Create main agent

        memory_query/conversation_id are the current turn's user text and
        conversation, used to narrow "Relevant Only" memory injection.
        """

        if not self.effective_model:
            frappe.throw(_("Agent model is not configured"))

        from huf.ai.prompt_resolver import resolve_prompt
        instructions = resolve_prompt(self.agent_doc) or ""

        from huf.ai.orchestration.deskai_fast_turn import try_fast_agent

        fast_agent = try_fast_agent(self, instructions, memory_query, conversation_id)
        if fast_agent is not None:
            return fast_agent

        # Append skill instructions, optional skill preamble, and skill prompts
        # (System usage) to the system prompt.
        try:
            from huf.ai.skills.loader import (
            	get_optional_skills_preamble,
            	get_skill_instructions,
            	get_skill_prompts,
            )

            skill_instructions = get_skill_instructions(self.agent_doc.agent_name)
            if skill_instructions:
                instructions += "\n\n" + skill_instructions

            optional_preamble = get_optional_skills_preamble(self.agent_doc.agent_name)
            if optional_preamble:
                instructions += "\n\n" + optional_preamble

            skill_prompts = get_skill_prompts(self.agent_doc.agent_name)
            system_prompts = [p["body"] for p in skill_prompts if p["usage"] == "System"]
            if system_prompts:
                instructions += "\n\n" + "\n\n".join(system_prompts)
        except Exception as e:
            frappe.log_error(
                title="Skill Instruction Error",
                message=f"Error injecting skill instructions: {str(e)}",
            )

        # Enhance instructions with tool descriptions
        if self.tools:
            tool_descriptions = []
            for tool in self.tools:
                if hasattr(tool, "description"):
                    tool_descriptions.append(f"- {tool.name}: {tool.description}")
                else:
                    tool_descriptions.append(f"- {tool.name}: {type(tool).__name__}")

            tools_instruction = f"""

    You have access to the following tools/functions that you can use to help answer questions:

    {chr(10).join(tool_descriptions)}

    IMPORTANT: When calling tools, the SDK will handle execution automatically.
    """
            instructions += tools_instruction

        if getattr(self.agent_doc, "voice_enabled", 0):
            from huf.ai.voice.language import reply_language_instruction
            instructions += "\n\n" + reply_language_instruction(getattr(self.agent_doc, "voice_language", None))

        instructions += """
            SYSTEM INSTRUCTION - LARGE CONTEXT REFERENCES:
            If you see a data payload or result formatted as a reference like [record_kind: summary · handle=DocType/Name], it means the full massive data payload was truncated to save space.
            You MUST use the `get_result_context` tool with that exact handle (e.g. DocType/Name) to fetch the full data if you need more details to answer the user's question.
            """

        if self.agent_doc.enable_conversation_data:
             instructions += """

                SYSTEM INSTRUCTION - MEMORY MANAGEMENT:
                You are equipped with a persistent memory system ('Conversation Data').
                1. AUTOMATIC SAVING: Whenever the user provides important information, YOU MUST immediately use the 'set_conversation_data' tool.
                2. DYNAMIC KEYS: You determine the key names (snake_case). E.g., 'student_profile', 'project_requirements'.
                3. DATA STRUCTURE:
                - If the user gives a simple value (e.g. name), save as a string.
                - If the user gives a list  save as an ARRAY.
                - If the user gives grouped info or a complex entity, save as an OBJECT.
                    Example: set_conversation_data(name="course_preferences", value={"primary": "CS", "alternatives": ["Math", "Physics"]})
                4. MEMORY CHECK: Check 'load_conversation_data' before asking redundant questions.
            """

        if getattr(self.agent_doc, "enable_memory", False):
            can_search = getattr(self.agent_doc, "enable_memory_search_tool", False)
            can_write = getattr(self.agent_doc, "enable_memory_write_tool", False)

            memory_lines = ["SYSTEM INSTRUCTION - LONG-TERM MEMORY:", "You have access to a persistent memory system across sessions."]
            if can_search:
                memory_lines.append(
                    "1. AUTOMATIC RECALL: Use the 'search_memory_records' tool whenever the user refers to past interactions, preferences, or context."
                )
            if can_write:
                memory_lines.append(
                    "2. PROACTIVE SAVING: Use the 'save_memory_record' tool when the user shares new facts, preferences, or important details about themselves or a project."
                )
                memory_lines.append(
                    "3. ACCURACY: When saving, provide a clear 'title' and detailed 'summary_text'. Set 'record_type' and 'scope_type' appropriately."
                )

            if can_search or can_write:
                instructions += "\n\n                " + "\n                ".join(memory_lines) + "\n            "

            try:
                from huf.ai.memory.injection import build_memory_injection

                injected_memory = build_memory_injection(self.agent_doc, conversation_id, memory_query)
                if injected_memory:
                    instructions += f"\n\n{injected_memory}\n"
            except Exception as e:
                frappe.log_error(title="Memory Injection Failed", message=str(e))

        if self.agent_doc.allow_chat:
            from huf.ai.capabilities import capability_enabled

            if capability_enabled(self.agent_doc, self.effective_model, "rich_elements"):
                from huf.ai.artifact_instructions import (
                	AI_ELEMENT_INSTRUCTIONS,
                	MEDIA_ELEMENT_INSTRUCTIONS,
                	MERMAID_ARTIFACT_INSTRUCTIONS,
                	MERMAID_ARTIFACT_INSTRUCTIONS_WITH_TOOL,
                	agent_has_media_tools,
                )
                from huf.ai.chart_artifact_instructions import (
                	CHART_ARTIFACT_INSTRUCTIONS,
                	CHART_ARTIFACT_INSTRUCTIONS_WITH_TOOL,
                )

                resolved_tool_names = {tool.name for tool in self.tools}

                if "render_chart" in resolved_tool_names:
                    instructions += CHART_ARTIFACT_INSTRUCTIONS_WITH_TOOL
                else:
                    instructions += CHART_ARTIFACT_INSTRUCTIONS

                element_instructions = AI_ELEMENT_INSTRUCTIONS
                if "render_mermaid" in resolved_tool_names:
                    element_instructions = element_instructions.replace(
                        MERMAID_ARTIFACT_INSTRUCTIONS,
                        MERMAID_ARTIFACT_INSTRUCTIONS_WITH_TOOL,
                    )
                instructions += element_instructions

                if agent_has_media_tools(self.agent_doc):
                    instructions += MEDIA_ELEMENT_INSTRUCTIONS

            if capability_enabled(self.agent_doc, self.effective_model, "document_artifacts"):
                from huf.ai.document_artifact_instructions import (
                    DOCUMENT_ARTIFACT_INSTRUCTIONS,
                    DOCUMENT_EXPORT_TOOL_INSTRUCTIONS,
                    agent_has_document_tools,
                )

                instructions += DOCUMENT_ARTIFACT_INSTRUCTIONS
                if agent_has_document_tools(self.agent_doc):
                    instructions += DOCUMENT_EXPORT_TOOL_INSTRUCTIONS

                # A Huf Desktop run with a workspace produces files on the user's machine: teach the
                # local office skills (or say plainly they are off), instead of leaving the agent to
                # pick the server export by default.
                if self.desktop_ctx:
                    from huf.ai.document_artifact_instructions import (
                        DESKTOP_DOCUMENT_FILE_INSTRUCTIONS_NO_SKILLS,
                        DESKTOP_DOCUMENT_FILE_INSTRUCTIONS_WITH_SKILLS,
                    )

                    if "desktop_skill_run" in {tool.name for tool in self.tools}:
                        instructions += DESKTOP_DOCUMENT_FILE_INSTRUCTIONS_WITH_SKILLS
                    else:
                        instructions += DESKTOP_DOCUMENT_FILE_INSTRUCTIONS_NO_SKILLS
                    # Generic files (code, html, markdown...) go to the workspace, not inline artifacts.
                    if "desktop_write_file" in {tool.name for tool in self.tools}:
                        from huf.ai.document_artifact_instructions import DESKTOP_WORKSPACE_FILE_INSTRUCTIONS

                        instructions += DESKTOP_WORKSPACE_FILE_INSTRUCTIONS

        # Inject Project-level instructions, if the conversation is scoped to a
        # HUF Project. This layer sits between the Agent's own instructions
        # (plus all hardcoded scaffolding above) and the conversation-level /
        # per-turn context assembled later in run_agent_sync / run_agent_stream.
        # No project set -> no-op, instructions stay byte-for-byte unchanged.
        if conversation_id:
            try:
                project = frappe.db.get_value("Agent Conversation", conversation_id, "project")
                if project:
                    project_instructions = frappe.db.get_value("HUF Project", project, "instructions")
                    if project_instructions:
                        instructions += "\n\n" + project_instructions
            except Exception as e:
                frappe.log_error(
                    title="Project Instruction Error",
                    message=f"Error injecting project instructions: {str(e)}",
                )

        model_settings = ModelSettings(
            temperature=self.agent_doc.temperature,
            top_p=self.agent_doc.top_p
        )

        model = self.provider.get_model(self.effective_model)

        agent = Agent(
            name=self.agent_doc.agent_name,
            instructions=instructions,
            model=model,
            tools=self.tools or [],
            model_settings=model_settings,
        )

        # Set max_turns from agent configuration
        from huf.ai.run_budget import effective_max_turns

        agent.max_turns = effective_max_turns(self.agent_doc.max_turns)

        if not hasattr(agent, "tools") or agent.tools is None:
            agent.tools = []

        return agent

def _is_user_allowed(agent_doc, user: str) -> bool:
    """Check if user is allowed to run this agent.

    Thin wrapper kept for backward compatibility with existing callers
    (e.g. huf/ai/handlers/agent_runner.py); delegates to the shared
    huf.ai.agent.access helper, which is now the single source of truth.
    """
    return _check_agent_access(agent_doc, user)

from huf.ai.subscription.agent_hooks import (_RUN_STATUS_CANONICAL, _canonical_run_status, is_passthrough_title, parked_runtime_name, queued_run_filters, run_passthrough_if_subscription, run_subscription_stream_interim, skip_summarization, title_from_first_message)  # noqa: E501


def _emit_run_lifecycle_event(run_doc, conversation, status, extra=None, user=None):
    """Emit a realtime lifecycle event for an Agent Run (Queued/Started/Success/Failed)."""
    try:
        message = {
            "type": "agent_run_status",
            "status": _canonical_run_status(status),
            "agent_run_id": run_doc.name,
            "conversation_id": conversation.name,
            "agent": run_doc.agent,
            "sequence": getattr(run_doc, "sequence", None),
        }
        if extra:
            message.update(extra)
        frappe.publish_realtime(
            event=f"conversation:{conversation.name}",
            message=message,
            user=user or frappe.session.user,
        )
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
            frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as exc:
        # Non-critical UI notification; do not fail the run.
        frappe.logger("huf").debug(f"Realtime publish failed: {exc!s}")


def _emit_conversation_title_updated(conversation_name, title):
    """Emit a realtime event when a conversation title is auto-named."""
    try:
        owner = frappe.db.get_value("Agent Conversation", conversation_name, "owner")
        if not owner:
            return
        frappe.publish_realtime(
            event=f"conversation:{conversation_name}",
            message={
                "type": "conversation_title_updated",
                "conversation_id": conversation_name,
                "title": title,
            },
            user=owner,
        )
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
            frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as exc:
        # Non-critical UI notification; do not fail the title update.
        frappe.logger("huf").debug(f"Realtime title update publish failed: {exc!s}")


def _parse_prompt_cache_options(prompt_cache_options):
    """Parse prompt caching options passed via API/runtime and return a dict."""
    if not prompt_cache_options:
        return {}

    if isinstance(prompt_cache_options, dict):
        return prompt_cache_options

    if isinstance(prompt_cache_options, str):
        try:
            parsed = json.loads(prompt_cache_options)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}

    return {}


def _resolve_prompt_cache_options(channel_id: str, prompt_cache_options=None) -> dict:
    """
    Resolve prompt-cache controls from runtime overrides + site config defaults.

    Site config (non-UI) format:
    {
      "default": {"openai_prompt_cache_retention": "24h"},
      "channels": {
        "api": {"openai_prompt_cache_retention": "6h"},
        "doc_event": {"openai_prompt_cache_retention": "24h"},
        "sse_stream": {"openai_prompt_cache_retention": "24h"}
      }
    }
    """
    resolved = {}
    site_defaults = frappe.conf.get("huf_prompt_cache_defaults")

    if isinstance(site_defaults, str):
        try:
            site_defaults = json.loads(site_defaults)
        except json.JSONDecodeError:
            site_defaults = {}

    if isinstance(site_defaults, dict):
        default_opts = site_defaults.get("default")
        if isinstance(default_opts, dict):
            resolved.update(default_opts)

        channel_opts = (site_defaults.get("channels") or {}).get((channel_id or "").lower())
        if isinstance(channel_opts, dict):
            resolved.update(channel_opts)

    runtime_opts = _parse_prompt_cache_options(prompt_cache_options)
    if runtime_opts:
        resolved.update(runtime_opts)

    return resolved

def _normalize_tool_args_json(args):
    """Return ``args`` as a JSON-encoded string suitable for storage in the
    ``Agent Tool Call.tool_args`` field, without double-encoding it.

    Per the OpenAI/litellm tool-call convention (see providers/litellm.py,
    where ``args`` originates from ``tool_call.function.arguments``), ``args``
    normally arrives already JSON-encoded as a string (e.g. '{"city": "X"}').
    Calling json.dumps() on that string again would wrap it in an extra layer
    of quoting/escaping ("double encoding"), so a plain string that is
    already valid JSON is stored as-is. Any other caller that legitimately
    passes structured data (a dict/list) - or a string that is NOT valid
    JSON - still gets json.dumps()'d exactly as before.
    """
    if isinstance(args, str):
        try:
            json.loads(args)
        except (ValueError, TypeError):
            return json.dumps(args)
        else:
            return args
    return json.dumps(args)


def _resolve_mcp_server_for_run(agent_run, tool_name):
    """MCP server that supplied `tool_name` to this run's agent (agent + skill servers only)."""
    try:
        agent = frappe.db.get_value("Agent Run", agent_run, "agent") if agent_run else None
        if not agent:
            return None
        servers = frappe.get_all(
            "Agent MCP Server",
            filters={"parent": agent, "parenttype": "Agent", "enabled": 1},
            pluck="mcp_server",
            order_by="idx asc",
        )
        try:
            from huf.ai.skills.loader import get_agent_skill_mcp_servers

            servers += get_agent_skill_mcp_servers(agent)
        except Exception as exc:  # skills are optional for attribution
            logger.debug(f"Skill MCP server lookup skipped: {exc!s}")
        seen = set()
        servers = [s for s in servers if s and not (s in seen or seen.add(s))]

        from huf.ai.mcp_client import resolve_mcp_tool_server

        return resolve_mcp_tool_server(tool_name, servers)
    except Exception as exc:
        logger.debug(f"MCP server attribution failed for {tool_name}: {exc!s}")
        return None


def _bound_procedure_run(tool_name, result):
    """Agent Procedure Run named by a bound-procedure wrapper result, if it exists (never raises)."""
    try:
        from huf.ai.graph.procedure_binding import procedure_run_from_tool_result

        run = procedure_run_from_tool_result(tool_name, result)
        return run if run and frappe.db.exists("Agent Procedure Run", run) else None
    except Exception:
        return None


def process_tool_call(agent_run, conversation, name=None, args=None, result=None, error=None, is_output=False, tool_call_id=None):
    """Process tool call - handle requests (insert) and outputs (update) separately"""
    try:
        touch_run_alive(agent_run)  # tool boundary: refresh liveness for sweep_stale_runs
        if is_output:
            filters = {
                "agent_run": agent_run,
                "status": "Queued"
            }
            if tool_call_id:
                filters["call_id"] = tool_call_id

            existing_queued = frappe.get_all(
                "Agent Tool Call",
                filters=filters,
                pluck="name",
                limit=1,
                order_by="creation asc"
            )

            if existing_queued:
                doc_id = existing_queued[0]
                doc = frappe.get_doc("Agent Tool Call", doc_id)

                if not error and result is not None:
                    # A tool that raised comes back as an "Error executing tool ..." string
                    # (or an error payload); record it as Failed, not Completed.
                    from huf.ai.providers.litellm import _tool_result_error_text, _tool_result_failed

                    if _tool_result_failed(result):
                        error = _tool_result_error_text(result)

                update_data = {}

                if result is not None:
                    # JSON field: store valid JSON-serializable value
                    if isinstance(result, (dict, list)):
                        update_data["tool_result"] = result
                    else:
                        val = str(result)
                        if len(val) > 140000:
                            val = val[:140000]
                        update_data["tool_result"] = {"output": val}

                from huf.ai.run_budget import tool_result_pending_approval

                pending_approval = not error and tool_result_pending_approval(result)
                if not error and not pending_approval:
                    from huf.ai.run_budget import tool_result_error

                    error = tool_result_error(result)
                if pending_approval:
                    # Parked for a human decision: not a failure and not done yet.
                    update_data["status"] = "Awaiting Approval"
                elif error:
                    update_data["status"] = "Failed"
                    update_data["error_message"] = str(error)[:140000]
                else:
                    update_data["status"] = "Completed"

                proc_run = _bound_procedure_run(name or doc.tool, result)
                if proc_run and not doc.agent_procedure_run:
                    update_data["agent_procedure_run"] = proc_run

                doc.update(update_data)
                if not guest_run.may("Agent Tool Call", "write", doc=doc):
                    frappe.throw(
                        _("Not permitted to update Agent Tool Call records."),
                        frappe.PermissionError,
                    )
                guest_run.allow_write(doc).save()

                # MA-10: keep the linked Agent Message's fetch_from tool fields
                # in sync when the tool call reaches a terminal state.
                from huf.ai.conversation_manager import sync_tool_status_to_message
                sync_tool_status_to_message(doc.name)

                return doc.name
            else:
                return None

        else:
            is_mcp_tool = 0
            mcp_server = None

            if name:
                mcp_tool_entry = _resolve_mcp_server_for_run(agent_run, name)
                if mcp_tool_entry:
                    is_mcp_tool = 1
                    mcp_server = mcp_tool_entry

            result_val = result
            if result_val is not None:
                # JSON field: store valid JSON-serializable value
                if not isinstance(result_val, (dict, list)):
                    val = str(result_val)
                    if len(val) > 140000:
                        val = val[:140000]
                    result_val = {"output": val}

            # Idempotency: a client-side tool call (see client_side_tool.py's
            # ``_get_or_create_call``) already inserted an ``Agent Tool Call``
            # row for this (call_id, agent_run) DURING execution, before this
            # function ever runs. Without this lookup we'd insert a second,
            # unpolled row here and point ``tool_call_ref`` at it instead of
            # the row the frontend/poller are actually using. call_id alone
            # is not unique across runs, so scope the lookup by agent_run too.
            existing_name = (
                frappe.db.get_value(
                    "Agent Tool Call",
                    {"call_id": tool_call_id, "agent_run": agent_run},
                    "name",
                )
                if tool_call_id
                else None
            )

            if existing_name:
                doc = frappe.get_doc("Agent Tool Call", existing_name)

                update_data = {}
                if name and not doc.tool:
                    update_data["tool"] = name
                if not doc.is_mcp_tool:
                    update_data["is_mcp_tool"] = is_mcp_tool
                if mcp_server and not doc.mcp_server:
                    update_data["mcp_server"] = mcp_server
                if args and not doc.tool_args:
                    update_data["tool_args"] = _normalize_tool_args_json(args)
                if result_val is not None and not doc.tool_result:
                    update_data["tool_result"] = result_val
                if error and not doc.error_message:
                    update_data["error_message"] = error
                if conversation and not doc.conversation:
                    update_data["conversation"] = conversation
                proc_run = _bound_procedure_run(name or doc.tool, result)
                if proc_run and not doc.agent_procedure_run:
                    update_data["agent_procedure_run"] = proc_run

                if update_data:
                    doc.update(update_data)
                    if not guest_run.may("Agent Tool Call", "write", doc=doc):
                        frappe.throw(
                            _("Not permitted to update Agent Tool Call records."),
                            frappe.PermissionError,
                        )
                    guest_run.allow_write(doc).save()
                return doc.name

            doc = frappe.get_doc({
                "doctype": "Agent Tool Call",
                "agent_run": agent_run,
                "conversation": conversation,
                "tool": name,
                "is_mcp_tool": is_mcp_tool,
                "mcp_server": mcp_server,
                "tool_args": _normalize_tool_args_json(args) if args else None,
                "tool_result": result_val,
                "error_message": error,
                "status": "Queued",
                "call_id": tool_call_id,
                "agent_procedure_run": _bound_procedure_run(name, result),
                **_idempotency_stamp(agent_run, tool_call_id),
                **_tool_trace_fields(is_mcp_tool),
            })
            if not guest_run.may("Agent Tool Call", "create"):
                frappe.throw(
                    _("Not permitted to create Agent Tool Call records."),
                    frappe.PermissionError,
                )
            guest_run.allow_write(doc).insert()
            return doc.name

    except frappe.PermissionError:
        raise
    except Exception as e:
        # Tool-call persistence boundary: any failure here corrupts run audit state.
        try:
            frappe.log_error(
                f"Error processing tool call: {str(e)}\n{frappe.get_traceback()}",
                "Agent Tool Call Error"
            )
        except Exception:
            # A failure while logging must never prevent the audit_incomplete
            # flag below from being set (or mask the original error).
            pass
        if agent_run:
            try:
                existing = frappe.db.get_value("Agent Run", agent_run, "audit_incomplete")
                note = f"tool call persistence ({name or tool_call_id}): {e!s}"
                combined = f"{existing}; {note}" if existing else note
                frappe.db.set_value(
                    "Agent Run", agent_run, "audit_incomplete", combined, update_modified=False
                )
            except Exception:
                # Never let audit-flagging failures mask the original error.
                pass
        return None

def log_tool_call(run_doc, conversation, raw_call, tool_result=None, error=None, is_output=False):
    name = raw_call.get("name") if isinstance(raw_call, dict) else getattr(raw_call, "name", None)
    args = raw_call.get("arguments") if isinstance(raw_call, dict) and not is_output else (getattr(raw_call, "arguments", None) if not is_output else None)
    call_id = raw_call.get("id") if isinstance(raw_call, dict) else getattr(raw_call, "id", None)

    # MA-08: propagate failure markers produced by provider modules so the
    # Agent Tool Call is recorded as Failed rather than Completed.
    if error is None and isinstance(raw_call, dict):
        if raw_call.get("failed"):
            error = raw_call.get("error_message") or "Tool execution failed"

    return process_tool_call(
        agent_run=run_doc.name,
        conversation=conversation.name,
        name=name,
        args=args,
        result=tool_result,
        error=error,
        is_output=is_output,
        tool_call_id=call_id
    )

def _copy_local_value(value, label):
    """Independent copy of one frappe.local value. deepcopy first; if that fails, rebuild the containers
    one by one (dict/list/set/tuple) and deepcopy each leaf, so nested state is never silently re-shared
    with the parent. A leaf that cannot be copied at all is shared and logged by path (never swallowed)."""
    try:
        return copy.deepcopy(value)
    except Exception as exc:
        logger.warning("frappe.local[%s] deepcopy failed (%s); copying container by container", label, exc)
    return _copy_piecewise(value, label)


def _copy_piecewise(value, path):
    if isinstance(value, dict):
        try:
            out = value.__class__()  # keep frappe._dict attribute access
        except Exception:
            out = {}
        for k, v in value.items():
            out[k] = _copy_piecewise(v, f"{path}.{k}")
        return out
    if isinstance(value, list):
        return [_copy_piecewise(v, f"{path}[{i}]") for i, v in enumerate(value)]
    if isinstance(value, set):
        return set(value)
    if isinstance(value, tuple):
        return tuple(_copy_piecewise(v, f"{path}[{i}]") for i, v in enumerate(value))
    try:
        return copy.deepcopy(value)
    except Exception as exc:
        logger.warning("frappe.local %s is not copyable (%s); shared with the parent", path, exc)
        return value


def _isolate_frappe_local():
    """Give the current (copied) context its own frappe.local dict; no-op if frappe has no such ContextVar."""
    try:
        from frappe.utils.local import _contextvar
    except ImportError:
        return
    parent = _contextvar.get(None) or {}
    fresh = {}
    # frappe.init() rebuilds these for the worker. Seed independent copies so a worker whose init is
    # stubbed (tests) or deferred still finds `session` and `flags` bound, while set_user() and flag
    # writes mutate the copies, never the parent's dicts. Everything else (db, site, initialised)
    # stays unset so a real init() does not early-return and never reuses the parent's connection.
    for key in ("session", "flags"):
        value = parent.get(key) if hasattr(parent, "get") else None
        if value is not None:
            fresh[key] = _copy_local_value(value, key)
    _contextvar.set(fresh)


def _run_async_safely(coro):
    """
    Safely execute an asyncio coroutine in a synchronous Frappe context.
    If an event loop is already running (e.g. nested inside a tool call),
    run the coroutine in a new thread, preserving Frappe's database context.
    """
    import asyncio
    import concurrent.futures
    import contextvars

    import frappe

    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if current_loop and current_loop.is_running():
        site = frappe.local.site
        user = getattr(frappe.session, "user", None)
        def _thread_worker():
            # Runs inside a copy of the caller's context so every ContextVar (draft agent, eval sandbox,
            # run_as, batch state) carries over. frappe.local is itself a ContextVar holding ONE dict,
            # and a context copy shares that dict object, so init/set_user/destroy would mutate (and
            # clear) the parent's session. Rebind it to a fresh dict first: the worker gets its own
            # frappe.local, every other ContextVar is still inherited, the parent's is untouched.
            _isolate_frappe_local()
            frappe.init(site)
            frappe.connect()
            if user:
                frappe.set_user(user)
            try:
                return asyncio.run(coro)
            finally:
                frappe.destroy()

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(contextvars.copy_context().run, _thread_worker).result()
    else:
        return asyncio.run(coro)


def _assert_helper_job_caller(conversation_name, agent_name):
    """The summarize/title helpers are whitelisted so jobs can import them by path, but a direct
    HTTP call must be the conversation's owner (or a System Manager) on the conversation's own agent.
    Without this any logged-in user could rewrite another user's conversation title or summary
    and spend any agent's model key. Queued jobs have no request and are unaffected. A call made inline during an HTTP request
    is checked as a request, not as a queued job."""
    if getattr(frappe.local, "request", None) is None:
        return
    row = frappe.db.get_value("Agent Conversation", conversation_name, ["agent", "owner"], as_dict=True)
    allowed = bool(row) and row.agent == agent_name and frappe.has_permission(
        "Agent Conversation", "write", conversation_name
    )
    if not allowed:
        frappe.throw(_("Conversation not found or access denied."), frappe.PermissionError)


@frappe.whitelist()
def run_background_summarization(conversation_name, agent_name):
    """
    Background job to summarize conversation history.
    """
    _assert_helper_job_caller(conversation_name, agent_name)
    if skip_summarization(conversation_name):
        return
    try:
        from huf.ai.prompt_resolver import resolve_summary_prompt

        agent_doc = frappe.get_doc("Agent", agent_name)
        conv_manager = ConversationManager(agent_name=agent_name)

        history_limit = agent_doc.history_limit or 20
        # Fetch slightly more than limit to check for overflow
        history = conv_manager.get_conversation_history(conversation_name, limit=history_limit + 20)

        if len(history) <= history_limit:
            return

        stored_summary = conv_manager.get_stored_summary(conversation_name)

        # Calculate overflow, ensuring we don't split tool-call pairs
        overflow_count = len(history) - history_limit
        try:
            summary_ratio = float(agent_doc.summary_ratio or 0.7)
        except (TypeError, ValueError):
            summary_ratio = 0.7
        summary_ratio = min(max(summary_ratio, 0.1), 0.95)
        # summary_ratio controls how much of the history gets folded into the
        # summary once overflow triggers; never compress less than the overflow.
        ratio_count = int(len(history) * summary_ratio)
        to_summarize_count = min(max(overflow_count, ratio_count), len(history) - 1)
        to_summarize, _remaining = safe_history_split(history, to_summarize_count)

        from huf.ai.providers.litellm import get_simple_completion
        summary_model = agent_doc.summary_model or agent_doc.model
        summary_provider = agent_doc.provider

        if agent_doc.summary_model:
            summary_provider = frappe.db.get_value("AI Model", agent_doc.summary_model, "provider")

        # Prepare input: Previous Summary + Overflow Messages
        summary_input_data = {
            "existing_summary": stored_summary or "None",
            "new_messages_to_incorporate": to_summarize
        }

        summary_prompt_template = resolve_summary_prompt(agent_doc)
        summary_prompt = summary_prompt_template.replace(
            "{summary_data}", json.dumps(summary_input_data, indent=2)
        )

        messages = [{"role": "user", "content": summary_prompt}]

        # Run completion (sync in this background job context or safely in thread if nested)
        new_summary_text = _run_async_safely(
            get_simple_completion(summary_model, messages, summary_provider)
        )
        if new_summary_text:
            conv_manager.update_stored_summary(conversation_name, new_summary_text)
            frappe.db.commit()  # nosemgrep: justified background-job commit

    except Exception as e:
        # Background job entry point: log full traceback for observability.
        logger.warning(f"Background summarization failed: {e!s}")
        frappe.log_error(
            f"Background summarization failed: {e!s}\n{frappe.get_traceback()}",
            "Agent Background Summarization Error"
        )

def _set_conversation_title_with_retry(conversation_name, title, current_title=None, max_retries=2):
    """Lock, check and save a generated title; returns True if it was saved.

    Without ``current_title`` there is nothing to compare against: the title is written
    directly with a plain deadlock retry (``huf.ai.conversation.title``).

    A MariaDB deadlock rolls back the whole transaction (row lock and check
    included), so on deadlock we roll back, pause briefly outside any open
    transaction, and redo the whole lock -> compare -> set -> commit sequence.
    A rename made in the meantime is never overwritten. Exhausted retries
    re-raise to the caller.
    """
    if current_title is None:
        _set_title_unchecked(conversation_name, title, max_retries=max_retries)
        return True
    for attempt in range(max_retries):
        try:
            latest = frappe.db.get_value("Agent Conversation", conversation_name, "title", for_update=True)
            if latest != current_title:
                return False  # renamed while the title was being generated
            frappe.db.set_value("Agent Conversation", conversation_name, "title", title)
            frappe.db.commit()  # nosemgrep: justified background-job commit
            return True
        except frappe.QueryDeadlockError:
            frappe.db.rollback()
            if attempt < max_retries - 1:
                time.sleep(0.2 * (attempt + 1))
                continue
            raise
    return False


@frappe.whitelist()
def generate_conversation_title(conversation_name, agent_name):
    """
    Background job to auto-name conversation based on context.
    """
    _assert_helper_job_caller(conversation_name, agent_name)
    try:
        # Check if title is still default to avoid overwriting user changes
        current_title = frappe.db.get_value("Agent Conversation", conversation_name, "title")
        if current_title and not (current_title.startswith("Chat with") or current_title.startswith("Conversation with") or current_title.startswith("Streaming chat with")):
             return

        conv_manager = ConversationManager(agent_name=agent_name)
        history = conv_manager.get_conversation_history(conversation_name, limit=5)
        if not history:
            return

        if is_passthrough_title(conversation_name):
            title_from_first_message(conversation_name, history)
            return
        prompt = f"""
        Analyze the following conversation start and generate a short, concise title (max 6 words).
        The title should summarize the user's intent or the main topic.
        Do not use quotes.
        Conversation:
        {json.dumps(history)}
        """

        agent_doc = frappe.get_doc("Agent", agent_name)
        provider = agent_doc.provider
        model = agent_doc.model

        from huf.ai.providers.litellm import get_simple_completion
        messages = [{"role": "user", "content": prompt}]
        title = _run_async_safely(get_simple_completion(model, messages, provider))
        if title:
            title = title.strip().strip('"').strip("'")
            safe_commit()  # new snapshot: the row may have changed during the call (1020)
            if not _set_conversation_title_with_retry(conversation_name, title, current_title):
                return
            _emit_conversation_title_updated(conversation_name, title)
    except Exception as e:
        # Background job entry point: log full traceback for observability.
        logger.warning(f"Conversation title generation failed: {e!s}")
        frappe.log_error(
            f"Conversation title generation failed: {e!s}\n{frappe.get_traceback()}",
            "Agent Conversation Title Error"
        )

def desktop_executor_origin_ip():
    """IP literal of the request that starts a remote-origin run (see ``request_origin_ip``)."""
    from huf.ai.desktop.executor import request_origin_ip

    return request_origin_ip()


def _resolve_desktop_request(desktop_executor_id, desktop_lease_secret=None, agent_doc=None):
    """Resolve an optional ``desktop_executor_id`` once, at run start (a conversation that is NOT
    desktop-hosted; see :func:`_resolve_desktop_for_run` for the hosted case).

    Returns ``(desktop_ctx, desktop_tools_status)``. Both are ``None`` when no
    id was supplied (the web/PWA never sends one), so callers see zero change.
    An id that is not a live lease owned by the session user is ignored with a
    warning; it never raises, so it cannot break the chat.

    The ctx carries ``origin``: ``desktop`` only when the request presented the lease secret, else
    ``remote``. A remote request needs the desktop's remote-control switch and the agent's
    ``allow_remote_desktop`` flag, otherwise the run proceeds WITHOUT desktop tools
    (``reason: remote_disabled``). ``agent_policy`` is the agent's effective desktop policy.
    """
    if not desktop_executor_id:
        return None, None
    try:
        from huf.ai.desktop import policy as desktop_policy
        from huf.ai.desktop import sessions as desktop_sessions
        from huf.ai.desktop.executor import lease_remote_control, origin_for, resolve_desktop_ctx

        ctx = resolve_desktop_ctx(desktop_executor_id, user=frappe.session.user)
        if ctx:
            origin = origin_for(desktop_executor_id, desktop_lease_secret, user=frappe.session.user)
            policy = desktop_policy.policy_from_agent(agent_doc)
            ctx = {**ctx, "origin": origin, "agent_policy": policy}
            if origin == "remote":
                origin_ip = desktop_executor_origin_ip()
                if origin_ip:
                    ctx["origin_ip"] = origin_ip
                gate = desktop_sessions.remote_gate(
                    {"remote_control": lease_remote_control(desktop_executor_id)}, policy
                )
                if gate:
                    frappe.logger("huf").warning(f"Ignoring desktop_executor_id: remote control off ({gate})")
                    return None, {"available": False, "reason": "remote_disabled"}
                desktop_sessions.audit(
                    "remote_run",
                    "allowed",
                    user=frappe.session.user,
                    device_id=ctx.get("device_id"),
                    origin="remote",
                    agent=getattr(agent_doc, "name", None),
                    ip=ctx.get("origin_ip") or None,
                )
    except Exception as exc:  # never break the chat over an optional feature
        frappe.logger("huf").warning(f"desktop executor resolution failed: {exc!s}")
        ctx = None
    if not ctx:
        frappe.logger("huf").warning(
            "Ignoring desktop_executor_id: no live lease owned by the session user"
        )
        return None, {"available": False, "reason": "executor_unavailable"}
    return ctx, {"available": True, "reason": None}


def _resolve_desktop_for_run(agent_doc, conversation, desktop_executor_id, desktop_lease_secret):
    """``(desktop_ctx, desktop_status, error)`` for a run.

    A desktop-hosted conversation always pins to its own device, from any client (a client-supplied
    ``desktop_executor_id`` is ignored): an offline device, a changed workspace or a disabled remote
    control gives a structured ``error`` and NEVER a server-side run. Any other conversation uses
    the optional ``desktop_executor_id`` exactly as before.
    """
    from huf.ai.desktop import sessions as desktop_sessions

    if desktop_sessions.is_hosted(conversation):
        return desktop_sessions.resolve_hosted_run(conversation, agent_doc, desktop_lease_secret)
    ctx, status = _resolve_desktop_request(desktop_executor_id, desktop_lease_secret, agent_doc)
    return ctx, status, None


def _with_desktop_status(result, status):
    if status is not None and isinstance(result, dict):
        result["desktop_tools"] = status
    return result


def _effective_solution(solution):
    """Honour ``solution`` only for server-side callers.

    ``run_agent_sync`` is whitelisted (and open to guests), so a ``solution`` supplied as an HTTP
    parameter must never stamp runs or conversations: usage, caps and blame depend on that stamp.
    Internal callers pass it as a keyword and it is absent from ``frappe.form_dict``.
    """
    if not solution:
        return None
    form = getattr(frappe, "form_dict", None) or {}
    if "solution" in form:
        return None
    if not frappe.db.exists("Solution", solution):
        return None
    return solution


@frappe.whitelist(allow_guest=True)
@compat_rate_limit(key="agent_name", limit=20, seconds=60, ip_based=True, user_based=True)
def run_agent_sync(
    agent_name: str,
    prompt: str = None,
    provider : str = None,
    model : str = None,
    channel_id: str = None,
    external_id: str = None,
    conversation_id: str = None,
    parent_run_id: str = None,
    orchestration_id: str = None,
    response_format = None,
    flow_run_id: str = None,
    flow_node_id: str = None,
    run_kind: str = None,
    prompt_template: str = None,
    prompt_version = None,
    parent_conversation_id: str = None,
    invoked_by_agent: str = None,
    prompt_cache_options=None,
    files=None,
    skip_user_message: bool = False,
    now=None,
    project: str = None,
    client_idempotency_key: str = None,
    desktop_executor_id: str = None,
    desktop_lease_secret: str = None,
    solution: str = None,
):
    """Run an agent synchronously (queue-first by default; see ``now``).

    ``solution`` (optional, server-side callers such as the gateway) stamps ``Agent Run.solution`` and a
    conversation created for this run; an unknown solution name is ignored.

    ``desktop_lease_secret`` (or the ``X-Huf-Lease-Secret`` header) is presented only by Huf
    Desktop: it makes the run desktop-origin. Without it a run pinned to a desktop is
    remote-origin. A desktop-hosted conversation always pins to its own device; when that cannot be
    done a structured error dict (``desktop_offline``, ``workspace_changed``, ``remote_disabled``,
    ``permission_denied``) is returned and nothing is created.

    ``allow_guest=True`` is intentional (Track-Item: ST-R4.3) — Agent has a
    per-agent ``allow_guest`` flag that is a deliberate, supported product
    feature, not dead weight. Do not remove this decorator to "clean up"
    guest access; that deletes a supported feature.

    Oracle-avoidance invariant this relies on: a nonexistent ``agent_name``
    and an existing agent with ``allow_guest=0`` must throw an identical
    ``frappe.PermissionError`` with the same message to a Guest caller — see
    the check a few lines below (``agent_doc is None or (frappe.session.user
    == "Guest" and not agent_doc.allow_guest)``). If you change either branch
    of that condition, keep the exception type and message identical for
    both cases, otherwise the exception shape becomes an oracle for
    enumerating agent names.

    The ``@compat_rate_limit`` decorator above applies to every
    caller, not only Guests. On Frappe v16 (``user_based=True``) authenticated
    callers are keyed by user and Guests by IP; on v15 ``user_based`` does not
    exist and the counter is IP-only. Its limit (20 calls/60s) is sized to
    be a no-op for a normal authenticated browser session while throttling a
    flooding script against an ``allow_guest=1`` agent.
    """

    if not agent_name:
        frappe.throw(_("Agent Name is required"))
    from huf.ai.agent.agent_form_api import reject_reserved_run_markers
    reject_reserved_run_markers(run_kind, channel_id)
    files = _normalize_files(files)
    if not channel_id:
        channel_id = "api"

    # A missing agent and a Guest-not-allowed agent must look identical to a
    # Guest caller — otherwise the exception type (DoesNotExistError vs
    # PermissionError) is an oracle for enumerating agent names.
    try:
        agent_doc = frappe.get_doc("Agent", agent_name)
    except frappe.DoesNotExistError:
        agent_doc = None
    if agent_doc is None or (frappe.session.user == "Guest" and not agent_doc.allow_guest):
        frappe.throw(_("Agent not found or access denied."), frappe.PermissionError)

    if agent_doc.disabled:
        frappe.throw(
            _("Agent '{0}' is disabled.").format(agent_name),
            frappe.ValidationError,
        )

    # B-10b: a direct HTTP call by a user honours allow_chat; in-process callers do not.
    from huf.ai.agent.access import assert_http_run_allows_chat

    assert_http_run_allows_chat(agent_doc)

    identity = resolve_run_identity_and_authorize(
        agent_doc,
        TRIGGER_DIRECT_API,
        {"user": frappe.session.user},
    )
    if not identity.authorized:
        frappe.throw(_(identity.reason), frappe.PermissionError)

    # An anonymous visitor on an allow_guest agent may write the run's own bookkeeping rows.
    guest_run.mark_guest_run(agent_name)

    if frappe.session.user == "Guest":
        # Guests may not redirect execution to a caller-chosen provider/model.
        provider = None
        model = None

    # Check model override permissions (ST-09.10)
    if not is_model_override_allowed(agent_doc, provider, model, user=frappe.session.user):
        frappe.throw(
            _("Model override not allowed for this agent"),
            frappe.PermissionError,
        )

    model_selection_context = {}  # filled by Model Routing (IP §12)
    resolved_provider, resolved_model, resolved_model_name = _resolve_effective_model(
        agent_doc,
        model=model,
        provider=provider,
        route=True,
        user=frappe.session.user,
        request_text=prompt,
        selection_context=model_selection_context,
    )

    # Spend cap, checked before a conversation or run is written (the streaming path does the same).
    budget = RunBudget.from_agent(agent_doc, parent_run_id=parent_run_id)
    if budget.spend_cap_usd:
        budget.check_spend(estimate_run_cost(agent_doc, model=resolved_model, provider=resolved_provider))

    _refusal = _admission_refusal(agent_name, parent_run_id, run_kind, conversation_id, client_idempotency_key)
    if _refusal:
        frappe.throw(_refusal, frappe.TooManyRequestsError)

    solution = _effective_solution(solution)
    stamp_kwargs = {"solution": solution} if solution else {}

    conv_manager = ConversationManager(
        agent_name=agent_name,
        channel=channel_id,
        external_id=external_id
    )
    if agent_doc.persist_conversation:
        conversation = conv_manager.get_or_create_conversation(
            title=f"Chat with {agent_name}",
            conversation_id=conversation_id,
            project=project,
            **stamp_kwargs
        )

    else:
        conversation = conv_manager.create_new_conversation(
            title=f"Chat with {agent_name}",
            project=project,
            **stamp_kwargs
        )

    # if conversation.model:
    #     if conversation.model != model:
    #          frappe.throw(
    #              _("Agent model has changed from {0} to {1}. Please start a new conversation.").format(conversation.model, model),
    #              frappe.ValidationError
    #          )
    # else:

    # Write only on a change: a run may be executing on this conversation right now.
    if conversation.model != resolved_model:
        frappe.db.set_value("Agent Conversation", conversation.name, "model", resolved_model)

    resolved_prompt_template = prompt_template
    if not resolved_prompt_template:
        if agent_doc.prompt_mode == "Local":
            resolved_prompt_template = None
        else:
            resolved_prompt_template = getattr(agent_doc, "agent_prompt", None)

    if resolved_prompt_template and prompt_version:
        prompt_data = frappe.db.get_value("Agent Prompt", resolved_prompt_template, ["prompt_group", "version"], as_dict=True)
        if prompt_data and prompt_data.prompt_group and prompt_data.version != int(prompt_version):
            exact_match = frappe.db.get_value("Agent Prompt", {"prompt_group": prompt_data.prompt_group, "version": int(prompt_version)}, "name")
            if exact_match:
                resolved_prompt_template = exact_match

    sequence = _next_run_sequence(conversation.name)

    desktop_ctx, desktop_status, desktop_error = _resolve_desktop_for_run(
        agent_doc, conversation, desktop_executor_id, desktop_lease_secret
    )
    if desktop_error:
        return desktop_error

    runtime_context = {
        "channel_id": channel_id,
        "external_id": external_id,
        "response_format": response_format,
        "prompt_template": prompt_template,
        "prompt_version": prompt_version,
        "resolved_prompt_template": resolved_prompt_template,
        "parent_conversation_id": parent_conversation_id,
        "invoked_by_agent": invoked_by_agent,
        "prompt_cache_options": prompt_cache_options,
        "files": files,
        "skip_user_message": skip_user_message,
    }
    if desktop_ctx:
        runtime_context["desktop"] = _desktop_runtime_context(desktop_ctx, conversation.name, sign=False)

    run_doc_data = {
        "doctype": "Agent Run",
        "agent": agent_name,
        "status": "Queued",
        "conversation": conversation.name,
        "prompt": prompt,
        "prompt_template": resolved_prompt_template,
        "model": resolved_model,
        "provider": resolved_provider,
        "model_selection_source": model_selection_context.get("model_selection_source", "agent_default"),
        "parent_run": parent_run_id,
        "is_child": 1 if parent_run_id else 0,
        "agent_orchestration": orchestration_id,
        "sequence": sequence,
        "runtime_context": frappe.as_json(runtime_context),
        **_trace_ids_for_new_run(parent_run_id),
    }

    # Persist the budget fields computed above (ST-09.2)
    run_doc_data["budget_deadline_at"] = budget.deadline_at
    run_doc_data["budget_depth"] = budget.current_depth
    run_doc_data["budget_ancestry"] = frappe.as_json(budget.ancestry)
    run_doc_data["budget_spend_usd"] = budget.spend_so_far_usd

    # Add flow linkage fields if provided
    if flow_run_id:
        run_doc_data["flow_run"] = flow_run_id
    if flow_node_id:
        run_doc_data["flow_node_id"] = flow_node_id
    from huf.ai.evals.sandbox import run_kind_for_new_run

    run_kind = run_kind_for_new_run(run_kind)  # child runs inside an eval scope stay eval runs
    if run_kind:
        run_doc_data["run_kind"] = run_kind
    if flow_run_id:
        flow_id = frappe.db.get_value("Agent Flow Run", flow_run_id, "flow_id")
        if flow_id:
            run_doc_data["flow_id"] = flow_id

    if solution:
        run_doc_data["solution"] = solution

    if client_idempotency_key:
        # A client that retries a request (network timeout, double-click)
        # must not fan out into a second Agent Run for the same logical
        # request. Scoped by conversation since idempotency_key alone is
        # not globally unique across conversations/clients.
        existing_run_name = frappe.db.get_value(
            "Agent Run",
            {"conversation": conversation.name, "idempotency_key": client_idempotency_key},
            "name",
        )
        if existing_run_name:
            existing_run = frappe.get_doc("Agent Run", existing_run_name)
            existing_pin = (
                frappe.parse_json(existing_run.runtime_context or "{}").get("desktop") or {}
            )
            if desktop_status is not None and existing_pin.get("executor_id") != desktop_executor_id:
                # The replayed run was never pinned to this executor: do not claim tools.
                desktop_status = {"available": False, "reason": "run_not_pinned"}
            return _with_desktop_status({
                "success": True,
                "queued": existing_run.status in ("Queued", "Started"),
                "status": existing_run.status,
                "response": existing_run.response if existing_run.status == "Success" else None,
                "provider": existing_run.provider,
                "agent_run_id": existing_run.name,
                "conversation_id": existing_run.conversation,
                "session_id": conv_manager.session_id,
                "sequence": existing_run.sequence,
            }, desktop_status)
        run_doc_data["idempotency_key"] = client_idempotency_key

    if not guest_run.may("Agent Run", "create"):
        frappe.throw(
            _("You do not have permission to create an Agent Run."),
            frappe.PermissionError
        )

    run_doc = frappe.get_doc(run_doc_data)
    guest_run.allow_write(run_doc).insert()
    if desktop_ctx:
        _sign_run_desktop_pin(run_doc, runtime_context, conversation.name)

    execution_kwargs = {
        "agent_name": agent_name,
        "run_id": run_doc.name,
        "conversation_id": conversation.name,
        "prompt": prompt,
        "provider": resolved_provider,
        "model": resolved_model,
        "channel_id": channel_id,
        "external_id": external_id,
        "response_format": response_format,
        "prompt_template": prompt_template,
        "prompt_version": prompt_version,
        "resolved_prompt_template": resolved_prompt_template,
        "parent_conversation_id": parent_conversation_id,
        "invoked_by_agent": invoked_by_agent,
        "prompt_cache_options": prompt_cache_options,
        "files": files,
        "skip_user_message": skip_user_message,
        "desktop_ctx": desktop_ctx,
    }

    is_queued = not getattr(agent_doc, "run_immediately", 0) and not _is_truthy(now)

    if is_queued:
        # Queue-first path: persist the Agent Run only. The user message is
        # created later by the worker while holding the conversation lock, so
        # two accepted requests for the same conversation cannot interleave
        # into each other's history. The prompt travels on the run itself.
        safe_commit()
        enqueue_job(
            "agent_run_interactive",
            "huf.ai.agent.integration._run_queued_agent",
            timeout=600,
            is_async=True,
            enqueue_after_commit=True,
            pool=_pool_for_agent(getattr(agent_doc, "name", None)),
            conversation_id=conversation.name,
        )
        _emit_run_lifecycle_event(run_doc, conversation, "queued")
        safe_commit()
        return _with_desktop_status({
            "success": True,
            "queued": True,
            "status": "Queued",
            "response": None,
            "provider": resolved_provider,
            "agent_run_id": run_doc.name,
            "conversation_id": conversation.name,
            "session_id": conv_manager.session_id,
            "sequence": sequence,
        }, desktop_status)

    if desktop_ctx and desktop_ctx.get("origin") == "desktop":
        # This request executes the run itself, so it is the one execution allowed to use the
        # pin's desktop origin. Claimed now, a client that sets the run back to Queued afterwards
        # gets it drained as remote.
        from huf.ai.desktop.executor import claim_desktop_pin

        claim_desktop_pin(run_doc.name)

    # Direct path (``now`` override or Agent.run_immediately): preserve the
    # existing immediate behavior — persist the user message up front and
    # execute inline. To keep the ordering guarantee, it must not jump ahead
    # of queued runs for the same conversation and must hold the same lock.
    if _has_queued_runs(conversation.name, exclude_run_id=run_doc.name):
        frappe.throw(
            _(
                "This conversation has queued runs pending. Wait for them to complete before using the direct-execution override."
            ),
            frappe.ValidationError,
        )

    lock_key = _conversation_lock_key(conversation.name)
    lock_acquired = False
    for attempt in range(_DIRECT_LOCK_ATTEMPTS):
        if frappe.cache().set(lock_key, 1, ex=_QUEUE_LOCK_TTL, nx=True):
            lock_acquired = True
            break
        if attempt < _DIRECT_LOCK_ATTEMPTS - 1:
            # Exponential backoff with jitter so concurrent direct-execution
            # waiters on the same conversation don't all retry in lockstep.
            backoff = _DIRECT_LOCK_RETRY_DELAY * (2 ** attempt)
            time.sleep(backoff + random.uniform(0, _DIRECT_LOCK_RETRY_DELAY))

    if not lock_acquired:
        frappe.throw(
            _(
                "This conversation is currently executing another run. Please try the direct-execution override again shortly."
            ),
            frappe.ValidationError,
        )

    # Close the check-then-lock race: a queued run may have been submitted
    # between the _has_queued_runs() check above and the lock acquisition.
    # Re-check while holding the lock; queued runs must not be jumped.
    if _has_queued_runs(conversation.name, exclude_run_id=run_doc.name):
        try:
            frappe.cache().delete(lock_key)
        except Exception as exc:
            # Defensive cleanup: must not mask the queued-runs validation error.
            frappe.logger("huf").debug(f"Cache lock delete failed: {exc!s}")
        frappe.throw(
            _(
                "This conversation has queued runs pending. Wait for them to complete before using the direct-execution override."
            ),
            frappe.ValidationError,
        )

    # Keep the lock alive for long direct runs (same heartbeat as the queued
    # drainer) so it cannot expire mid-run and let a drainer run concurrently.
    heartbeat = _RunHeartbeat(lock_key)
    heartbeat.start()
    try:
        if prompt and not str(prompt).startswith("[SILENT_TRIGGER]") and not skip_user_message:
            conv_manager.add_message(conversation, "user", prompt, resolved_provider, resolved_model, agent_name, run_doc.name)
        else:
            _link_preexisting_user_message(conversation.name, run_doc.name)
        safe_commit()

        return _with_desktop_status(_execute_agent_run(**execution_kwargs), desktop_status)
    finally:
        heartbeat.stop()
        try:
            frappe.cache().delete(lock_key)
        except Exception as exc:
            # Defensive finally cleanup: must not suppress the original exception.
            frappe.logger("huf").debug(f"Cache lock delete failed: {exc!s}")
        # A queued run may have arrived while we held the lock; wake a drainer.
        try:
            if _has_queued_runs(conversation.name):
                _enqueue_drain(conversation.name)
        except Exception as exc:
            # Defensive finally cleanup: must not suppress the original exception.
            frappe.logger("huf").warning(f"Drain enqueue failed: {exc!s}")


def _admission_refusal(agent_name, parent_run_id, run_kind, conversation_id=None, client_idempotency_key=None):
    """Refusal message from the opt-in run cap (site config, see ``huf.ai.agent.admission``), else None."""
    from huf.ai.agent.admission import EVAL_RUN_KIND, admission_message, limits
    from huf.ai.evals.sandbox import run_kind_for_new_run

    if not any(limits().values()):
        return None  # off by default: no queries
    if client_idempotency_key and conversation_id and frappe.db.exists(
        "Agent Run", {"conversation": conversation_id, "idempotency_key": client_idempotency_key}
    ):
        return None  # a replay creates no new run
    exempt = bool(parent_run_id) or run_kind_for_new_run(run_kind) == EVAL_RUN_KIND
    return admission_message(agent_name, is_child=exempt)


def _normalize_files(files):
    """Accept ``files`` as a list or a JSON string (form-encoded API callers send a string).

    Anything that is not a list of dicts afterwards is dropped so image embedding never
    iterates characters of a string.
    """
    raw = files
    if isinstance(files, str):
        try:
            files = json.loads(files) if files.strip() else None
        except ValueError:
            files = None
    if isinstance(files, dict):
        files = [files]
    if not isinstance(files, list):
        files = None
    result = [f for f in files if isinstance(f, dict)] if files else []
    if raw and not result:
        frappe.logger("huf").warning("files argument could not be parsed into attachment dicts; ignoring it")
    return result or None


def _is_truthy(value):
    """Interpret API/runtime boolean-ish values (e.g. ``now``)."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


@frappe.whitelist(allow_guest=True)
def get_agent_run_status(agent_run_id: str):
    """Return the status/result of an Agent Run for queue-first clients.

    Polling fallback for clients that cannot receive the ``agent_run_status``
    realtime events (guests, external API consumers). Permissions mirror
    ``run_agent_sync``: guests need an agent that allows guest access;
    logged-in users must be allowed to use the agent.
    """
    if not agent_run_id:
        frappe.throw(_("Agent Run ID is required"))

    run = frappe.db.get_value(
        "Agent Run",
        agent_run_id,
        [
            "name",
            "agent",
            "status",
            "response",
            "error_message",
            "conversation",
            "owner",
            "tool_setup_warnings",
            "audit_incomplete",
        ],
        as_dict=True,
    )
    if not run:
        frappe.throw(_("Agent Run not found: {0}").format(agent_run_id), frappe.DoesNotExistError)

    agent_doc = frappe.get_doc("Agent", run.agent)
    assert_agent_access(agent_doc, user=frappe.session.user)

    # Record-level gate: check run ownership for the caller
    conversation_owner = frappe.db.get_value("Agent Conversation", run.conversation, "owner") if run.conversation else run.owner
    caller = frappe.session.user
    if caller == "Guest":
        if not agent_doc.allow_guest or conversation_owner != "Guest":
            frappe.throw(_("Not permitted to view this run"), frappe.PermissionError)
    elif "System Manager" not in frappe.get_roles(caller):
        if conversation_owner != caller and not has_capability(caller, "agent.view_all"):
            frappe.throw(_("Not permitted to view this run"), frappe.PermissionError)

    agent_message_id = None
    if run.status in ("Success", "Failed"):
        agent_message_id = frappe.db.get_value(
            "Agent Message",
            {"agent_run": run.name, "role": "agent"},
            "name",
            order_by="creation desc",
        )

    return {
        "success": True,
        "queued": run.status in ("Queued", "Started"),
        "status": run.status,
        "response": run.response if run.status == "Success" else None,
        "error": run.error_message if run.status == "Failed" else None,
        "agent_run_id": run.name,
        "conversation_id": run.conversation,
        "runtime_name": parked_runtime_name(run),
        "agent": run.agent,
        "agent_message_id": agent_message_id,
        "tool_setup_warnings": run.tool_setup_warnings,
        "audit_incomplete": run.audit_incomplete,
    }


def _update_agent_run_stats(agent_name):
    """Update the denormalized run stats on the Agent doc.

    Uses a single atomic UPDATE that does not bump ``modified`` and performs
    no optimistic-lock read, so parallel runs on the same agent cannot trip
    the ``tabAgent`` TimestampMismatchError race. A stats failure must never
    fail a user run.
    """
    try:
        frappe.db.sql(
            "UPDATE `tabAgent` SET `total_run`=%s, `last_run`=%s WHERE `name`=%s",
            (*live_run_stats(agent_name), agent_name),
        )
    except frappe.TimestampMismatchError:
        pass
    except Exception as e:
        frappe.logger("huf").warning(
            f"Failed to update run stats for agent '{agent_name}': {e}"
        )


def _notify_sub_agent_failure(agent_name, error_msg, parent_conversation_id, invoked_by_agent, channel_id=None, external_id=None, parent_run=None):
    """Sub-Agent Failure Lifecycle Hook: silent auto-awaken trigger + realtime notice."""
    # 1. Silent Auto-Awaken Trigger
    try:
        silent_trigger = f"[SILENT_TRIGGER] The sub-agent '{agent_name}' encountered an error during its background task.\nError:\n{error_msg}"
        # NOTE: no ``now=1`` — the direct path can deadlock against the
        # parent conversation lock.
        enqueue_job(
            "agent_run_background",
            "huf.ai.agent.integration.run_agent_sync",
            timeout=300,
            is_async=True,
            agent_name=invoked_by_agent,
            prompt=silent_trigger,
            parent_conversation_id=None,
            # The awaken is downstream of this run: it carries the run so Max Depth bounds a loop.
            parent_run_id=parent_run,
            conversation_id=parent_conversation_id,
            channel_id=channel_id,
            external_id=external_id,
        )
    except Exception as hook_err:
        frappe.log_error(
            title="Agent Integration Error",
            message=f"Error in Sub-Agent Failure Hook: {str(hook_err)}",
        )

    # 2. Real-Time UI Notification
    frappe.publish_realtime(
        event=f"conversation:{parent_conversation_id}",
        message={
            "type": "sub_agent_failed",
            "agent_name": agent_name,
            "status": "Failed",
            "result": error_msg
        },
        user=frappe.session.user
    )


def _execute_agent_run(*args, draft_overrides=None, **kwargs):
    """Run with the draft Agent doc active (if any) so loaders that look an agent up by name see it."""
    if not draft_overrides:
        return _execute_agent_run_impl(*args, draft_overrides=draft_overrides, **kwargs)
    from huf.ai.agent.draft.context import draft_agent_context

    name = kwargs.get("agent_name") or (args[0] if args else None)
    draft_doc = apply_draft_overrides(frappe.get_doc("Agent", name), draft_overrides)
    with draft_agent_context(draft_doc):
        return _execute_agent_run_impl(*args, draft_overrides=draft_overrides, **kwargs)


def _execute_agent_run_impl(
    agent_name,
    run_id,
    conversation_id,
    prompt=None,
    provider=None,
    model=None,
    channel_id=None,
    external_id=None,
    response_format=None,
    prompt_template=None,
    prompt_version=None,
    resolved_prompt_template=None,
    parent_conversation_id=None,
    invoked_by_agent=None,
    prompt_cache_options=None,
    files=None,
    skip_user_message=False,
    desktop_ctx=None, draft_overrides=None,
):
    """Execute an agent against an existing Agent Run and conversation.

    Shared execution logic for direct (``now`` / ``run_immediately``) and
    queued runs. The Agent Run is created by the caller; the user message is
    persisted by the caller (direct path) or by the queued worker while
    holding the conversation lock. This function never creates another run
    or user message.
    """
    files = _normalize_files(files)
    from huf.ai.agent.draft.context import current_draft_agent

    agent_doc = (current_draft_agent(agent_name) if draft_overrides else None) or apply_draft_overrides(
        frappe.get_doc("Agent", agent_name), draft_overrides
    )
    resolved_provider, resolved_model, resolved_model_name = _resolve_effective_model(
        agent_doc,
        model=model,
        provider=provider,
    )

    passthrough = run_passthrough_if_subscription(**locals())
    if passthrough is not None:
        return passthrough

    conv_manager = ConversationManager(
        agent_name=agent_name,
        channel=channel_id,
        external_id=external_id
    )
    conversation = frappe.get_doc("Agent Conversation", conversation_id)
    # A desktop-hosted conversation never runs without a live pin to its own device (a queued run
    # drained after the desktop went offline fails here instead of running on the server).
    from huf.ai.desktop import sessions as desktop_sessions

    desktop_sessions.assert_hosted_pin(conversation, desktop_ctx)
    run_doc = frappe.get_doc("Agent Run", run_id)
    # Reconstruct and cache the budget (ST-09.2)
    budget = RunBudget.from_run_doc(run_doc)
    set_current_budget(budget)
    # Mark the run for its duration (ST-09.5 point a)
    frappe.flags.huf_current_agent_run_id = run_doc.name

    from huf.ai.observability import propagation as _trace_propagation

    # entered immediately before the try so the finally always exits it (RQ threads are reused)
    _trace_scope = _trace_propagation.adopt_row("Agent Run", run_doc.name)
    _trace_scope.__enter__()
    try:
        if run_doc.status in ("Queued", "Failed"):
            # Queued pickup: transition atomically. A Stop that failed the run after the drainer's
            # pre-check (status now Failed, or the guarded UPDATE matches no row) must win.
            if run_doc.status == "Failed" or not _guarded_start_queued_run(run_doc.name):
                frappe.logger("huf").info(
                    f"Run {run_doc.name} left Queued before pickup (cancelled?); not executing"
                )
                return {"success": False, "cancelled": True, "agent_run_id": run_doc.name}
            run_doc.status = "Started"
        from huf.ai.run_control import CANCELLED_BY_USER, is_run_cancelled

        if is_run_cancelled(run_doc.name):
            _guarded_fail_started_run(run_doc.name, CANCELLED_BY_USER)
            frappe.db.commit()
            return {"success": False, "cancelled": True, "agent_run_id": run_doc.name}

        run_doc.db_set("start_time", now_datetime())

        # Optimized history fetching with dynamic limit + buffer.
        # This turn's user message was persisted just before execution: inline
        # (direct path) or by the queued worker under the conversation lock.
        # The lock serializes queued runs per conversation, so the trailing
        # user message is always this run's own turn — drop it from history
        # because ``prompt`` carries the full turn.
        user_message_persisted = skip_user_message or bool(
            prompt and not str(prompt).startswith("[SILENT_TRIGGER]")
        )
        fetch_limit = (agent_doc.history_limit or 20) + 10
        history = conv_manager.get_conversation_history(conversation.name, limit=fetch_limit, include_images=True)
        history = _history_without_pending_user_turn(history, user_message_persisted)
        history = compact_history(agent_doc, conversation.name, history, agent_name=agent_name, agent_run=run_doc.name)
        _blocked = input_blocked_message(agent_doc, prompt, agent_name=agent_name, run_doc=run_doc, conversation=conversation)
        if _blocked:
            return finish_blocked_run_sync(conv_manager, conversation, run_doc, _blocked, prompt=prompt, provider=resolved_provider, model=resolved_model, agent_name=agent_name)

        # Check for multi-run orchestration mode
        # Skip if already called from orchestration to prevent infinite loop
        if agent_doc.enable_multi_run and channel_id not in ("orchestration", "orchestration_planning"):
            if channel_id in _NO_ORCHESTRATION_CHANNELS:
                # A draft test must not leave a live orchestration (it would run the saved
                # agent against records the draft discard deletes), and an eval case cannot
                # wait on one. Finalize the run so it is never left 'Started'.
                _guarded_finish_started_run(
                    run_doc.name, "Failed", error_message=_MULTI_RUN_SKIPPED_MESSAGE, end_time=now_datetime()
                )
                return {
                    "success": False,
                    "response": None,
                    "mode": "multi_run",
                    "multi_run_skipped": True,
                    "agent_run_id": run_doc.name,
                }
            from huf.ai.orchestration.orchestrator import create_orchestration
            orch_name = create_orchestration(
                agent_name,
                prompt,
                parent_run_id=run_doc.name,
                conversation_id=run_doc.conversation
            )

            touch_run_alive(run_doc.name)
            run_doc.db_set({
                "agent_orchestration": orch_name,
                "status": "Started", # Mark as started, but not "Success" yet
                "response": f"Orchestration started. Job ID: {orch_name}"
            })
            transaction_checkpoint(reason="agent_streaming_progress")
            return {
                "success": True,
                "response": f"Orchestration started: {orch_name}",
                "orchestration_id": orch_name,
                "mode": "multi_run",
                "agent_run_id": run_doc.name
            }
        frappe.db.set_value("Agent Run", run_doc.name, "status", "Started", update_modified=True)
        touch_run_alive(run_doc.name)
        _emit_run_lifecycle_event(run_doc, conversation, "started")
        safe_commit()
        transaction_checkpoint(reason="agent_streaming_progress")

        _update_agent_run_stats(agent_name)
        transaction_checkpoint(reason="agent_streaming_progress")

        manager = AgentManager(
            agent_name,
            provider_override=resolved_provider,
            model_override=resolved_model,
            conversation_id=conversation_id,
            desktop_ctx=desktop_ctx, draft_overrides=draft_overrides,
            agent_run_id=run_doc.name,
            request_text=prompt,
        )

        if manager.tool_setup_warnings:
            run_doc.db_set(
                "tool_setup_warnings", "; ".join(manager.tool_setup_warnings), update_modified=False
            )

        if (prompt_template or prompt_version) and resolved_prompt_template:
            manager.agent_doc.prompt_mode = "Template"
            manager.agent_doc.agent_prompt = resolved_prompt_template
            manager.agent_doc.prompt_version_locked = 0

        agent = manager.create_agent(memory_query=prompt, conversation_id=conversation_id)

        # Build knowledge context for mandatory sources
        knowledge_context = None
        try:
            from huf.ai.knowledge.context_builder import build_knowledge_context, inject_knowledge_context

            knowledge_context = build_knowledge_context(
                agent_name=agent_name,
                user_query=prompt,
                max_tokens=agent_doc.max_knowledge_tokens or 4000,
                agent_doc=agent_doc,
            )
        except (ImportError, ValueError, TypeError, KeyError, AttributeError, RuntimeError,
                frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError):
            # Abort the run instead of continuing with partial state.
            # Mandatory knowledge context is required for this agent; failing here
            # prevents inconsistent tool-call messages from being committed later.
            error_msg = _("Failed to build knowledge context for this agent run.")
            frappe.log_error(
                frappe.get_traceback(),
                "Knowledge context build failed — aborting agent run"
            )
            _guarded_finish_started_run(run_doc.name, "Failed", error_message=error_msg)
            return {
                "success": False,
                "error": error_msg,
                "agent_run_id": run_doc.name,
                "conversation_id": conversation.name,
                "session_id": conv_manager.session_id,
            }

        # Parse response_format if string
        if response_format and isinstance(response_format, str):
            try:
                response_format = json.loads(response_format)
            except json.JSONDecodeError:
                pass

        resolved_prompt_cache = _resolve_prompt_cache_options(channel_id, prompt_cache_options)

        context = {
            "channel": channel_id,
            "external_id": external_id,
            "conversation_history": history,
            "agent_name": agent_name,
            "draft_overrides": draft_overrides,
            "response_format": response_format,
            "conversation_id": conversation.name,
            "agent_run_id": run_doc.name,
            "prompt_cache_options": resolved_prompt_cache,
            "files": files,
            # T4.13: current turn's request text (see agent_surfaces.build_surface_state).
            "request_text": prompt,
        }

        context_strategy = agent_doc.context_strategy or "Summarize"
        history_limit = agent_doc.history_limit or 20
        stored_summary = conv_manager.get_stored_summary(conversation.name)

        if context_strategy == "Summarize":
            # Just inject the stored summary. Actual summarization happens in background.
            if stored_summary:
                history = [{"role": "system", "content": f"Context Summary: {stored_summary}"}] + history
        elif context_strategy == "FIFO":
            if len(history) > history_limit:
                history = safe_history_slice(history, history_limit)

        # Inject Conversation Data Snapshot if enabled and auto-injection is not disabled (defaults to 1 if not specified)
        if agent_doc.enable_conversation_data and getattr(agent_doc, "inject_conversation_data", 1) and conversation.conversation_data:
             try:
                data_snapshot = json.loads(conversation.conversation_data)
                # Filter to only show name/value to save tokens, excluding hidden/non-injected variables
                simplified_items = {}
                for item in data_snapshot.get("items", []):
                    if item.get("auto_inject") is False or item.get("inject_mode") == "hidden":
                        continue
                    simplified_items[item["name"]] = item["value"]

                if simplified_items:
                    data_msg = f"CURRENT MEMORY STATE (Conversation Data): {json.dumps(simplified_items, ensure_ascii=False)}"
                    # Insert right after summary but before user messages
                    insert_idx = 1 if stored_summary else 0
                    history.insert(insert_idx, {"role": "system", "content": data_msg})
             except (json.JSONDecodeError, TypeError, KeyError) as e:
                 frappe.logger("huf").warning(
                     f"Skipped conversation_data memory snapshot for conversation "
                     f"{conversation.name}: {e}"
                 )

        # Inject User-usage skill prompts before the current user message.
        try:
            from huf.ai.skills.loader import get_skill_prompts

            skill_prompts = get_skill_prompts(agent_name)
            user_prompts = [p["body"] for p in skill_prompts if p["usage"] == "User"]
            if user_prompts:
                prompt = "\n\n".join(user_prompts) + "\n\n" + (prompt or "")
        except Exception as e:
            frappe.log_error(
                title="Skill Prompt Error",
                message=f"Error injecting user skill prompts: {str(e)}",
            )

        base_prompt = f"""
            Current user message:
            {prompt}
        """
        base_prompt += getattr(agent, "huf_prompt_context", "") or ""

        # Inject knowledge context if available
        if knowledge_context and knowledge_context.get("skipped_sources"):
            run_doc.db_set("knowledge_sources_skipped", json.dumps(knowledge_context["skipped_sources"]))

        if knowledge_context and knowledge_context.get("context_text"):
            enhanced_prompt = inject_knowledge_context(base_prompt, knowledge_context)

            # Store knowledge usage in run document
            if knowledge_context.get("sources_used"):
                run_doc.db_set({
                    "knowledge_sources_used": json.dumps(knowledge_context["sources_used"]),
                    "chunks_injected": len(knowledge_context.get("chunks_used", []))
                })
        else:
            enhanced_prompt = base_prompt

        from huf.ai.context_segments import (
        	compute_prefix_breakpoints,
        	compute_segment_tokens,
        	compute_tools_breakdown,
        	reconcile_composition,
        )
        segment_tokens = compute_segment_tokens(
            agent_doc, agent, resolved_model_name, resolved_provider, history, knowledge_context, prompt
        )

        # Opt-in only -- off unless a site operator sets
        # huf_retain_system_prompts_enabled in site_config. See
        # huf/ai/system_prompt_retention.py for why this defaults off (D15).
        from huf.ai.system_prompt_retention import maybe_snapshot_system_prompt
        maybe_snapshot_system_prompt(
            run_doc.name, agent_name, conversation.name, getattr(agent, "instructions", None)
        )

        # Serialize tools for prefix fingerprinting
        try:
            tools_schema = serialize_tools(getattr(agent, "tools", None) or [])
        except Exception as e:
            tools_schema = None
            frappe.logger("huf").warning(
                f"Failed to serialize tools for prefix fingerprinting (sync, agent={agent_name}): {e!s}"
            )

        # Get static prefix and latest user message for prefix fingerprinting
        static_prefix = (resolved_prompt_cache.get("static_prefix") or "").strip() if resolved_prompt_cache else None

        prefix_breakpoints = compute_prefix_breakpoints(
            agent_doc, agent, resolved_model_name, resolved_provider, history,
            tools=tools_schema,
            static_prefix=static_prefix if static_prefix else None,
            latest_user=prompt
        )
        tools_breakdown = compute_tools_breakdown(
            _normalize_model_name(resolved_model_name, resolved_provider),
            getattr(agent, "tools", None),
            manager.tool_sources,
        )

        context = {
            "channel": channel_id,
            "external_id": external_id,
            "conversation_history": history,
            "agent_name": agent_name,
            "draft_overrides": draft_overrides,
            "response_format": response_format,
            "conversation_id": conversation.name,
            "agent_run_id": run_doc.name,
            "prompt_cache_options": resolved_prompt_cache,
            "files": files,
            "request_text": prompt,
        }
        async def _run_with_mcp_pool():
            from huf.ai.mcp_client import mcp_session_pool
            async with mcp_session_pool():
                return await RunProvider.run(agent, enhanced_prompt, resolved_provider, resolved_model_name, context)

        try:
            result = _run_async_safely(_run_with_mcp_pool())
        finally:
            # New snapshot: rows committed during the call would otherwise fail later writes (1020).
            safe_commit()

        new_items = getattr(result, "new_items", []) or []

        client_side_tool_calls = []
        tool_call_message_map = {}  # call_id -> Agent Message name

        for item in new_items:
            if item.type == "tool_call_item":
                raw = item.raw_item
                tool_call_id = log_tool_call(run_doc, conversation, raw, is_output=False)

                tool_name = getattr(raw, "name", "Unknown Tool")
                tool_args = getattr(raw, "arguments", "{}")
                call_id = getattr(raw, "id", None)

                tool_type = frappe.db.get_value("Agent Tool Function", {"tool_name": tool_name}, "types")
                if tool_type == "Client Side Tool":
                    client_side_tool_calls.append({
                         "id": call_id,
                         "type": "function",
                         "function": {
                             "name": tool_name,
                             "arguments": tool_args
                        },
                        # Agent Tool Call docname — the unambiguous key the frontend
                        # sends back to huf.ai.client_side_tool.submit_client_tool_result.
                        # ``call_id`` (above) is kept for backward compatibility.
                        "tool_call_ref": tool_call_id
                    })

                msg_content = f"Requesting Tool: {tool_name}\nArguments: {tool_args}"

                message_doc = conv_manager.add_message(
                    conversation,
                    role="agent",
                    content=msg_content,
                    provider=resolved_provider,
                    model=resolved_model,
                    agent=agent_name,
                    run_name=run_doc.name,
                    kind="Tool Call",
                    tool_call=tool_call_id,
                    tool_call_id=call_id,
                    tool_calls=[{
                        "id": call_id,
                        "type": "function",
                        "function": {"name": tool_name, "arguments": tool_args}
                    }]
                )
                if call_id:
                    tool_call_message_map[call_id] = message_doc.name
                transaction_checkpoint(reason="agent_streaming_progress")

            elif item.type == "tool_call_output_item":
                raw = item.raw_item
                try:
                    tool_result = json.loads(raw.get("output")) if raw and raw.get("output") else None
                except (json.JSONDecodeError, TypeError):
                    frappe.log_error(
                        frappe.get_traceback(),
                        "Tool result JSON parse failed — using raw output"
                    )
                    tool_result = raw.get("output")

                updated_tool_call_id = log_tool_call(run_doc, conversation, raw, tool_result=tool_result, is_output=True)

                if updated_tool_call_id:
                    # Get tool call doc to check status
                    tool_call_doc = frappe.get_doc("Agent Tool Call", updated_tool_call_id)
                    tool_status = tool_call_doc.status or "Completed"
                    # A parked call is stored as Awaiting Approval but clients still render its confirmation card from the
                    # result, so the realtime event reports it like a completed call.
                    event_status = "Completed" if tool_status in ("Awaiting Approval", "Pending") else tool_status
                    tool_name = tool_call_doc.tool or "Unknown Tool"
                    call_id = tool_call_doc.call_id

                    # Update the original Tool Call message in place so request + result
                    # are stored in a single Agent Message row.
                    message_name = tool_call_message_map.get(call_id)
                    if not message_name:
                        message_name = frappe.db.get_value("Agent Message", {"tool_call": updated_tool_call_id}, "name")

                    tool_call_dict = {
                        "id": call_id,
                        "type": "function",
                        "function": {"name": tool_name, "arguments": tool_call_doc.tool_args or "{}"}
                    }

                    from huf.ai.conversation_manager import update_tool_call_message
                    updated = update_tool_call_message(
                        message_name=message_name,
                        tool_call_id=call_id,
                        tool_call=[tool_call_dict],
                        result_content=tool_result,
                        agent_doc=agent_doc,
                        status=tool_status,
                    )

                    if not updated:
                        # Fallback: separate Tool Result message routed through the Result Store.
                        from huf.ai.results.messages import add_tool_result_message
                        message_name = add_tool_result_message(
                            conv_manager, conversation, run_doc.name, tool_result, tool_name, tool_status,
                            updated_tool_call_id, call_id, agent_doc, resolved_provider, resolved_model, agent_name,
                        )

                    # Emit socket event for tool call completed/failed
                    # Always emit, even if message not found (e.g., for image generation which creates its own message)
                    # For image generation, try to find the Image message created by the tool
                    if not message_name and tool_name == "generate_image":
                        # Look for Image message created by this tool call
                        image_message = frappe.db.get_value(
                            "Agent Message",
                            {
                                "conversation": conversation.name,
                                "agent_run": run_doc.name,
                                "kind": "Image"
                            },
                            "name",
                            order_by="creation desc",
                            limit=1
                        )
                        if image_message:
                            message_name = image_message

                    # Awaiting Approval is pending, not a failure: it must never arrive as tool_call_failed.
                    event_type = "tool_call_failed" if event_status == "Failed" else "tool_call_completed"
                    frappe.publish_realtime(
                        event=f'conversation:{conversation.name}',
                        message={
                            "type": event_type,
                            "conversation_id": conversation.name,
                            "agent_run_id": run_doc.name,
                            # LLM-issued call id: the key tool_call_started and the SSE tool_call
                            # chunk use, so clients can fold this onto the row those created.
                            # ``tool_call_ref`` is the Agent Tool Call docname.
                            "tool_call_id": call_id or updated_tool_call_id,
                            "call_id": call_id or None,
                            "tool_call_ref": updated_tool_call_id,
                            "message_id": message_name or None,
                            "tool_name": tool_name,
                            "tool_status": event_status,
                            "tool_result": tool_result if event_status in ("Completed", "Awaiting Approval") else None,
                            "error": tool_call_doc.error_message if tool_status == "Failed" else None,
                        },
                        user=frappe.session.user,
                    )

        final_output = getattr(result, "final_output", str(result))
        from huf.ai.run_budget import MAX_ROUNDS_MESSAGE

        if final_output == MAX_ROUNDS_MESSAGE:
            error_msg = _max_turns_error_text()
            _guarded_finish_started_run(
                run_doc.name, "Failed", error_message=error_msg, end_time=now_datetime(),
                **_spend_fields_for_failed_run(getattr(result, "usage", None), getattr(result, "cost", 0)),
            )
            _emit_run_lifecycle_event(run_doc, conversation, "failed", {"error": error_msg})
            return {
                "success": False,
                "error": error_msg,
                "error_kind": "max_turns",
                "agent_run_id": run_doc.name,
                "conversation_id": conversation.name,
                "session_id": conv_manager.session_id,
            }
        final_output = guard_output(agent_doc, final_output, agent_name=agent_name, run_doc=run_doc, conversation=conversation)
        usage = getattr(result, "usage", None)
        cost = getattr(result, "cost", 0)
        # Default for the no-usage path; the `if usage:` block below re-prices
        # with real token counts.
        from huf.ai.cost_calculator import resolve_run_cost as _resolve_default_cost

        # Placeholder; the `if usage:` block below prices the run with real token counts.
        cost_info = {"cost": None, "source": "unknown", "status": "unavailable", "snapshot_json": None}
        if not usage:
            try:
                cost_info = _resolve_default_cost(
                    result, resolved_model_name, None, 0, 0
                )
            except (AttributeError, TypeError, ValueError, KeyError, RuntimeError):
                cost_info = {"cost": None, "source": "unknown", "status": "failed", "snapshot_json": None}
        cost = cost_info["cost"]
        input_tokens = 0
        output_tokens = 0
        cached_tokens = 0
        cache_creation_tokens = 0
        cache_skipped_unsupported_model = False
        cache_skipped_below_min_tokens = False

        if usage:

            round_usage = extract_round_usage(usage)
            input_tokens = round_usage["input_tokens"]
            output_tokens = round_usage["output_tokens"]
            cached_tokens = round_usage["cache_read_tokens"]
            cache_creation_tokens = round_usage["cache_write_tokens"]

            usage_dict = normalise_usage_payload(usage)
            if usage_dict is not None:
                cache_skipped_unsupported_model = bool(usage_dict.get("cache_skipped_unsupported_model", False))
                cache_skipped_below_min_tokens = bool(usage_dict.get("cache_skipped_below_min_tokens", False))
            else:
                cache_skipped_unsupported_model = bool(getattr(usage, "cache_skipped_unsupported_model", False))
                cache_skipped_below_min_tokens = bool(getattr(usage, "cache_skipped_below_min_tokens", False))

            try:
                from huf.ai.cost_calculator import resolve_run_cost

                cost_info = resolve_run_cost(
                    result,
                    model_name=resolved_model_name,
                    litellm_model=_normalize_model_name(resolved_model_name, resolved_provider),
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cached_tokens=cached_tokens,
                    cache_creation_tokens=cache_creation_tokens,
                )
            except (ImportError, AttributeError, TypeError, ValueError, KeyError, RuntimeError) as e:
                frappe.logger("huf").warning(
                    f"Cost calculation failed for {resolved_model_name} in sync: {e}"
                )
                cost_info = {"cost": None, "source": "unknown", "status": "failed", "snapshot_json": None}
            cost = cost_info["cost"]

            # Computed OUTSIDE the try below: the conversation-metrics update
            # swallows its exceptions, and total_tokens is read again by the
            # Agent Run write further down. Leaving the assignment inside the
            # try would let a failure there surface as a NameError at the later
            # read instead of the warning this except is meant to produce.
            # usage is normally a plain dict here, so getattr() would always miss;
            # read the normalised payload and fall back to the parts.
            total_tokens = (usage_dict or {}).get("total_tokens") or (input_tokens + output_tokens)

            safe_commit()  # no open snapshot, so the increment below cannot hit 1020
            try:
                frappe.db.sql("""
                    UPDATE `tabAgent Conversation`
                    SET
                        total_input_tokens = total_input_tokens + %s,
                        total_output_tokens = total_output_tokens + %s,
                        total_tokens = total_tokens + %s,
                        total_cost = total_cost + %s
                    WHERE name = %s
                """, (input_tokens, output_tokens, total_tokens, cost or 0, conversation.name))
            except (RuntimeError, TypeError, ValueError,
                    frappe.ValidationError, frappe.PermissionError) as e:
                frappe.logger("huf").warning(
                    f"Failed to update conversation metrics: {str(e)}"
                )

            # usage_dict carries the richer provider-usage shape (see
            # providers/litellm.py _finalize_usage_totals); fields absent from
            # it (older provider shapes, or a usage payload that failed to
            # normalise) are written as None, never coerced to 0 — a 0 would
            # silently distort every downstream average.
            usage_payload = usage_dict or {}
            billed_input_tokens = usage_payload.get("billed_input_tokens")
            if billed_input_tokens is None:
                billed_input_tokens = input_tokens
            peak_context_tokens = usage_payload.get("peak_context_tokens")
            round_count = usage_payload.get("round_count")
            tool_exchange_tokens = usage_payload.get("tool_exchange_tokens")
            round_prompt_tokens = usage_payload.get("round_prompt_tokens") or []
            # round_prompt_tokens[0] is the round-1, pre-call prompt size —
            # the same measurement point as segment_tokens. Comparing against
            # the run's summed billed_input_tokens instead would flag a
            # divergence on every multi-round run and make the warning useless.
            round1_prompt_tokens = round_prompt_tokens[0] if round_prompt_tokens else None
            composition_reconciliation = reconcile_composition(
                segment_tokens, tool_exchange_tokens, round1_prompt_tokens
            )

            # Snapshotted at write time so later AI Model edits cannot rewrite
            # history for this run.
            provider_brand = (
                frappe.get_cached_value("AI Provider", resolved_provider, "provider_brand")
                if resolved_provider
                else None
            )
            model_context_window = resolve_model_context_window(
                resolved_model, resolved_provider, provider_brand
            )
            # `Agent Run.{peak_context_tokens,round_count,model_context_window}`
            # are DB-level `NOT NULL DEFAULT 0` Int columns (confirmed via
            # `describe`), even though the values feeding them above are
            # legitimately `None` for "truly unmeasured" (e.g.
            # resolve_model_context_window()'s own documented contract, or a
            # usage payload that never set peak_context_tokens/round_count).
            # 0 is the doctype's own stated sentinel for "not set" (see
            # resolve_model_context_window()'s docstring: "0 and NULL both
            # mean 'not set'"), so coalescing here — same pattern already
            # used for billed_input_tokens above — avoids failing the whole
            # Agent Run write with `(1048, "Column '<name>' cannot be
            # null")` for any model/usage shape that leaves these unset.
            if peak_context_tokens is None:
                peak_context_tokens = 0
            if round_count is None:
                round_count = 0
            if model_context_window is None:
                model_context_window = 0

            frappe.db.set_value("Agent Run", run_doc.name, {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cached_tokens": cached_tokens,
                "cache_creation_tokens": cache_creation_tokens,
                "cost": cost or 0,
                "billed_input_tokens": billed_input_tokens,
                "peak_context_tokens": peak_context_tokens,
                "total_tokens": total_tokens,
                "cache_skipped_unsupported_model": 1 if cache_skipped_unsupported_model else 0,
                "round_count": round_count,
                "model_context_window": model_context_window,
                "provider_path": getattr(result, "provider_path", None),
                "execution_mode": "sync",
                "usage_snapshot": json.dumps({
                    "schema_version": 2,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cache_read_tokens": cached_tokens,
                    "cache_creation_tokens": cache_creation_tokens,
                    "cache_skipped_unsupported_model": cache_skipped_unsupported_model,
                    "cache_skipped_below_min_tokens": cache_skipped_below_min_tokens,
                    "total_tokens": total_tokens,
                    "completeness": "provider_reported" if usage else "estimated",
                    "segment_tokens": segment_tokens,
                    "tools_breakdown": tools_breakdown,
                    "prefix_breakpoints": prefix_breakpoints,
                    "billed_input_tokens": billed_input_tokens,
                    "peak_context_tokens": peak_context_tokens,
                    "round_count": round_count,
                    "tool_exchange_tokens": tool_exchange_tokens,
                    "round_prompt_tokens": round_prompt_tokens,
                    "composition_reconciliation": composition_reconciliation,
                }),
                "cost_source": resolve_cost_source(resolved_model, cost),
                "cost_calculation_status": cost_info["status"],
                "pricing_snapshot": cost_info["snapshot_json"],
            })

        from huf.ai.orchestration.cancel import finish_if_cancelled
        if stopped := finish_if_cancelled(run_doc, conversation):
            return stopped
        agent_message = conv_manager.add_message(conversation, "agent", final_output, resolved_provider, resolved_model, agent_name, run_doc.name)

        r_res = context.get("reasoning_resolution") if context else None
        r_snap = json.dumps(r_res.to_dict()) if r_res else None

        run_update = {
            "status": "Success",
            "response": final_output,
            "prompt": prompt,
            "model": resolved_model,
            "provider": resolved_provider,
            "end_time": now_datetime()
        }
        if r_snap:
            run_update["reasoning_snapshot"] = r_snap

        # Guarded on status='Started': a concurrent sweep_stale_runs / cancel must not be
        # overwritten by a late Success.
        _finalized_here = _guarded_finish_started_run(
            run_doc.name, "Success", **{k: v for k, v in run_update.items() if k != "status"}
        )
        from huf.ai.memory.extraction import enqueue_memory_extraction, should_extract_memory

        # Extraction runs never queue another extraction (no recursion).
        if _finalized_here and should_extract_memory(agent_doc, run_doc.run_kind):
            enqueue_memory_extraction(agent_doc, run_doc)
        _emit_run_lifecycle_event(
            run_doc,
            conversation,
            "success",
            {
                "response": final_output,
                "agent_message_id": getattr(agent_message, "name", None),
            },
        )
        safe_commit()
        mark_run_citations(run_doc.name, final_output)
        transaction_checkpoint(reason="agent_streaming_progress")

        # Handle Sub-Agent Success Lifecycle Hook
        if parent_conversation_id and invoked_by_agent:
            # 1. Silent Auto-Awaken Trigger
            # We bypass Agent Message insertion and use a silent trigger to hide the intermediate execution from the UI
            try:
                silent_trigger = f"[SILENT_TRIGGER] The sub-agent '{agent_name}' has responded. IMPORTANT: DO NOT assume this means the task was successful. Read the result carefully and appropriately relay it to the user.\nResult:\n{final_output}"
                # NOTE: no ``now=1`` here. The parent conversation may still be
                # locked by the worker that just finished this sub-agent; the
                # direct path would fail to acquire the lock and the awaken
                # would be lost (deadlock). Going through the queue-first
                # drainer lets the post-release sweep pick it up.
                enqueue_job(
                    "agent_run_background",
                    "huf.ai.agent.integration.run_agent_sync",
                    timeout=300,
                    is_async=True,
                    agent_name=invoked_by_agent,
                    prompt=silent_trigger,
                    parent_conversation_id=None,
                    # The awaken is downstream of this run: it carries the run so Max Depth bounds a loop.
                    parent_run_id=run_doc.name,
                    conversation_id=parent_conversation_id,
                    channel_id=channel_id,
                    external_id=external_id,
                )
            except (ValueError, KeyError, TypeError, AttributeError,
                    frappe.DoesNotExistError, frappe.ValidationError,
                    frappe.PermissionError, frappe.TimestampMismatchError) as hook_err:
                frappe.logger("huf").warning(f"Agent hook dispatch failure: {hook_err!s}")

            except Exception as hook_err:  # boundary exception handler: agent hook dispatcher
                frappe.log_error(
                    f"Error in Sub-Agent Success Hook: {str(hook_err)}\n{frappe.get_traceback()}",
                    "Agent Integration Error"
                )

            # 3. Real-Time UI Notification
            frappe.publish_realtime(
                event=f"conversation:{parent_conversation_id}",
                message={
                    "type": "sub_agent_completed",
                    "agent_name": agent_name,
                    "status": "Success",
                    "result": final_output
                },
                user=frappe.session.user
            )

        # Auto-naming check
        if agent_doc.autonaming_of_conversation_title:
            conv_title = conversation.title
            if conv_title and (
                conv_title.startswith("Chat with")
                or conv_title.startswith("Conversation with")
                or conv_title.startswith("Streaming chat with")
            ):
                enqueue_job(
                    "housekeeping",
                    "huf.ai.agent.integration.generate_conversation_title",
                    conversation_name=conversation.name,
                    agent_name=agent_name
                )

        if context_strategy == "Summarize":
            current_history_len = len(history)
            if current_history_len >= history_limit:
                 enqueue_job(
                    "housekeeping",
                    "huf.ai.agent.integration.run_background_summarization",
                    conversation_name=conversation.name,
                    agent_name=agent_name
                )

        structured = None
        try:
            structured = json.loads(final_output)
        except (TypeError, ValueError):
            pass

        return {
            "success": True,
            "response": final_output,
            "tool_calls_made": len(tool_call_message_map),
            "delivered_reply": run_delivery.delivered(run_doc.name),
            "client_side_tool_calls": client_side_tool_calls,
            "structured": structured,
            "provider": resolved_provider,
            "agent_run_id": run_doc.name,
            "conversation_id": conversation.name,
            "session_id": conv_manager.session_id
        }

    except (ProviderUnavailableError, ProviderError) as e:
        # Provider-level failure (connection refused, model not pulled, bad
        # model prefix, empty response, HTTP 404/429/401/5xx from a legacy
        # provider module). Surface it as a failed run — never as assistant
        # message content.
        error_msg = str(e)
        error_kind = getattr(e, "kind", None) or "unknown"
        log_error_msg = redact_text(getattr(e, "log_message", error_msg))
        _guarded_finish_started_run(run_doc.name, "Failed", error_message=error_msg)
        frappe.log_error(
            title="Huf Provider",
            message=f"Provider unavailable for agent '{agent_name}': {log_error_msg}",
        )
        _emit_run_lifecycle_event(run_doc, conversation, "failed", {"error": error_msg})

        # Handle Sub-Agent Failure Lifecycle Hook
        if parent_conversation_id and invoked_by_agent:
            _notify_sub_agent_failure(agent_name, error_msg, parent_conversation_id, invoked_by_agent, channel_id, external_id, parent_run=run_doc.name)

        return {
            "success": False,
            "error": error_msg,
            "error_kind": error_kind,
            "agent_run_id": run_doc.name,
            "conversation_id": conversation.name,
            "session_id": conv_manager.session_id
        }

    except Exception as e:
        error_msg = str(e)
        error_kind = classify_status(getattr(e, "status_code", None), f"{type(e).__name__} {error_msg}")

        if "ContextWindowExceededError" in error_msg:
            try:
                frappe.db.set_value("Agent Conversation", conversation.name, "is_active", 0)
                transaction_checkpoint(reason="agent_streaming_progress")

                error_msg = _("This conversation has exceeded the maximum token limit. Please start a new conversation to continue.")

                conv_manager.add_message(
                    conversation=conversation,
                    role="agent",
                    content=error_msg,
                    provider=resolved_provider,
                    model=resolved_model,
                    agent=agent_name,
                    run_name=run_doc.name,
                    kind="Error"
                )
                transaction_checkpoint(reason="agent_streaming_progress")
            except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
                    frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as inner_e:
                frappe.logger("huf").warning(
                    f"Failed to handle context window error in sync: {str(inner_e)}"
                )

        elif "RateLimitError" in error_msg:
            try:
                error_msg = _("You have reached the API rate limit (requests/tokens per minute). Please wait a moment and try again.")

                conv_manager.add_message(
                    conversation=conversation,
                    role="agent",
                    content=error_msg,
                    provider=resolved_provider,
                    model=resolved_model,
                    agent=agent_name,
                    run_name=run_doc.name,
                    kind="Error"
                )
                transaction_checkpoint(reason="agent_streaming_progress")
            except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
                    frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as inner_e:
                frappe.logger("huf").warning(
                    f"Failed to handle rate limit error in sync: {str(inner_e)}"
                )

        error_msg = redact_text(error_msg)
        _guarded_finish_started_run(run_doc.name, "Failed", error_message=error_msg)
        frappe.log_error(f"Agent Run Error: {redact_text(frappe.get_traceback())}", "Huf")
        _emit_run_lifecycle_event(run_doc, conversation, "failed", {"error": error_msg})

        # Handle Sub-Agent Failure Lifecycle Hook
        if parent_conversation_id and invoked_by_agent:
            # 1. Silent Auto-Awaken Trigger
            try:
                silent_trigger = f"[SILENT_TRIGGER] The sub-agent '{agent_name}' encountered an error during its background task.\nError:\n{error_msg}"
                # NOTE: no ``now=1`` — see the success hook above; the direct
                # path can deadlock against the parent conversation lock.
                enqueue_job(
                    "agent_run_background",
                    "huf.ai.agent.integration.run_agent_sync",
                    timeout=300,
                    is_async=True,
                    agent_name=invoked_by_agent,
                    prompt=silent_trigger,
                    parent_conversation_id=None,
                    # The awaken is downstream of this run: it carries the run so Max Depth bounds a loop.
                    parent_run_id=run_doc.name,
                    conversation_id=parent_conversation_id,
                    channel_id=channel_id,
                    external_id=external_id,
                )
            except (ValueError, KeyError, TypeError, AttributeError,
                    frappe.DoesNotExistError, frappe.ValidationError,
                    frappe.PermissionError, frappe.TimestampMismatchError) as hook_err:
                frappe.logger("huf").warning(f"Agent hook dispatch failure: {hook_err!s}")

            except Exception as hook_err:  # boundary exception handler: agent hook dispatcher
                frappe.log_error(
                    f"Error in Sub-Agent Failure Hook: {str(hook_err)}\n{frappe.get_traceback()}",
                    "Agent Integration Error"
                )

            # 3. Real-Time UI Notification
            frappe.publish_realtime(
                event=f"conversation:{parent_conversation_id}",
                message={
                    "type": "sub_agent_failed",
                    "agent_name": agent_name,
                    "status": "Failed",
                    "result": error_msg
                },
                user=frappe.session.user
            )

        return {
            "success": False,
            "error": error_msg,
            "error_kind": error_kind,
            "agent_run_id": run_doc.name,
            "conversation_id": conversation.name,
            "session_id": conv_manager.session_id
        }
    finally:
        # Clear the run context flag (ST-09.5 point a)
        frappe.flags.huf_current_agent_run_id = None
        _trace_scope.__exit__(None, None, None)


# Conversation-scoped execution lock for queued runs. Serializes workers of
# the same conversation (so a history snapshot never observes a later turn)
# without blocking runs of other conversations. Uses the same cache set
# nx/ex convention as huf/ai/knowledge/indexer.py.
_QUEUE_LOCK_TTL = 600
_QUEUE_HEARTBEAT_INTERVAL = 180  # refresh lock every 3 minutes
_QUEUE_ORPHANED_QUEUED_AGE = 60  # seconds before a Queued run is considered orphaned
_DIRECT_LOCK_ATTEMPTS = 3
_DIRECT_LOCK_RETRY_DELAY = 1


def _guarded_fail_started_run(run_name: str, message: str) -> bool:
    """Fail a run only if still 'Started' (atomic vs. sweep_stale_runs / other finalizers).

    Returns True only when the UPDATE changed a row.
    """
    frappe.db.sql(
        """update `tabAgent Run` set status='Failed', error_message=%s, end_time=%s, modified=%s
        where name=%s and status='Started'""",
        (message, now_datetime(), now_datetime(), run_name),
    )
    n = getattr(getattr(frappe.db, "_cursor", None), "rowcount", None)
    if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
        return n > 0
    return frappe.db.get_value("Agent Run", run_name, "status") == "Failed"


def _save_partial_reply(conv_manager, conversation, text, provider, model, agent_name, run_name) -> bool:
    """Best-effort save of a partial reply; never raises so the guarded fail that follows always runs."""
    try:
        safe_commit()  # new snapshot, then lock the row so no write lands mid-save (MariaDB 1020)
        frappe.db.get_value("Agent Conversation", conversation.name, "name", for_update=True)
        conv_manager.add_message(conversation, "agent", text, provider, model, agent_name, run_name)
        return True
    except Exception as exc:
        frappe.logger("huf").warning(f"Partial reply save failed for {run_name}: {exc!r}")
        return False


def _guarded_start_queued_run(run_name: str) -> bool:
    """Move a run Queued -> Started only if it is still 'Queued' (atomic vs. a concurrent Stop).

    Returns True only when the UPDATE changed a row; commits so a concurrent cancel sees it.
    """
    ts = now_datetime()
    frappe.db.sql(
        """update `tabAgent Run` set status='Started', modified=%s
        where name=%s and status='Queued'""",
        (ts, run_name),
    )
    n = getattr(getattr(frappe.db, "_cursor", None), "rowcount", None)
    if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
        changed = n > 0
    else:
        changed = frappe.db.get_value("Agent Run", run_name, "status") == "Started"
    if changed:
        frappe.db.commit()
    return changed


def _guarded_fail_queued_run(run_name: str, message: str) -> bool:
    """Fail a run only if still 'Queued' (atomic vs. the drainer starting it).

    Commits so a concurrent drainer sees the result, then emits the realtime 'failed' event.
    Returns True only when the UPDATE changed a row.
    """
    ts = now_datetime()
    frappe.db.sql(
        """update `tabAgent Run` set status='Failed', error_message=%s, end_time=%s, modified=%s
        where name=%s and status='Queued'""",
        (message, ts, ts, run_name),
    )
    n = getattr(getattr(frappe.db, "_cursor", None), "rowcount", None)
    if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
        changed = n > 0
    else:
        changed = frappe.db.get_value("Agent Run", run_name, "status") == "Failed"
    if not changed:
        return False
    try:
        frappe.db.commit()
    except Exception as exc:  # commit is best-effort here; request teardown commits too
        frappe.logger("huf").warning(f"Commit after failing queued run {run_name} failed: {exc!r}")
    try:
        row = frappe.db.get_value(
            "Agent Run", run_name, ["agent", "conversation", "sequence", "owner"], as_dict=True
        )
        if row:
            # Deliver to the run's owner (the initiating user), not whoever pressed Stop.
            _emit_run_lifecycle_event(
                SimpleNamespace(name=run_name, agent=row.get("agent"), sequence=row.get("sequence")),
                SimpleNamespace(name=row.get("conversation")),
                "failed",
                {"error": message},
                user=row.get("owner") or None,
            )
    except Exception as exc:
        frappe.logger("huf").debug(f"Failed-run lifecycle event emission failed for {run_name}: {exc!r}")
    return True


_NO_ORCHESTRATION_CHANNELS = ("draft_test", "eval")
_MULTI_RUN_SKIPPED_MESSAGE = (
    "This agent runs as a multi-step orchestration, which draft tests and evals do not start, so nothing ran."
)


def _max_turns_error_text() -> str:
    """User-facing max-turns text. The literal lives here so string extraction sees it;
    run_budget.MAX_TURNS_ERROR is the same English text and stays the detection key."""
    return _(
        "The agent reached its maximum number of tool-call turns before finishing. "
        "Increase the agent's max turns (capped by Agent Settings) or simplify the request."
    )


def _spend_fields_for_failed_run(usage, cost) -> dict:
    """Agent Run token/cost columns for a run that failed after spending (e.g. max turns),
    so the tool rounds it paid for are still recorded."""
    try:
        round_usage = extract_round_usage(usage) if usage else None
        if not round_usage:
            return {"cost": flt(cost) if cost else 0}
        usage_dict = normalise_usage_payload(usage) or {}
        input_tokens = round_usage["input_tokens"]
        output_tokens = round_usage["output_tokens"]
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_tokens": round_usage["cache_read_tokens"],
            "cache_creation_tokens": round_usage["cache_write_tokens"],
            "total_tokens": usage_dict.get("total_tokens") or (input_tokens + output_tokens),
            "cost": flt(cost) if cost else 0,
        }
    except (TypeError, ValueError, KeyError, AttributeError):
        return {}


def _guarded_finish_started_run(run_name: str, status: str, **fields) -> bool:
    """Finalize a run (Success/Failed) only if still 'Started'; all fields land in one UPDATE.

    Returns False (debug log, no raise) when someone else (sweep_stale_runs, cancel) already
    finalized the run, so a late Success cannot overwrite e.g. 'Failed (Stale run)'.
    """
    fields = {k: v for k, v in fields.items() if k not in ("status", "modified")}
    ts = now_datetime()
    cols = ", ".join(f"`{k}`=%s" for k in fields)
    sql = f"update `tabAgent Run` set status=%s, {cols + ', ' if cols else ''}modified=%s where name=%s and status='Started'"
    frappe.db.sql(sql, (status, *fields.values(), ts, run_name))
    n = getattr(getattr(frappe.db, "_cursor", None), "rowcount", None)
    if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
        changed = n > 0
    else:  # driver did not report a usable rowcount: trust the row itself
        changed = frappe.db.get_value("Agent Run", run_name, "status") == status
    if not changed:
        frappe.logger("huf").debug(f"Agent Run {run_name} already finalized; skipped {status} write")
        return False
    # Safety net: a terminal run must not leave Queued/Started tool calls behind (shown as "Running").
    try:
        from huf.ai.run_control import mark_cancelled_tool_calls, settle_parked_tool_calls
        settle_parked_tool_calls(run_name)
        mark_cancelled_tool_calls(run_name, message="Run finished before the tool completed")
    except Exception:
        frappe.logger("huf").warning(f"could not close open tool calls of run {run_name}")
    from huf.ai.agent.regenerate import settle_for_run
    settle_for_run(run_name, status)
    return True


def _conversation_lock_key(conversation_id: str) -> str:
    return f"agent_run_conv_{conversation_id}"


def _next_run_sequence(conversation_id: str) -> int:
    """Return the next per-conversation sequence number (atomic via Redis INCR)."""
    seq_key = f"agent_run_seq:{conversation_id}"
    try:
        return int(frappe.cache().incr(seq_key))
    except (RuntimeError, TypeError, ValueError, AttributeError):
        # Redis/cache unavailable: gaps are acceptable; 0 lets the drain loop fall
        # back to creation-time ordering.
        return 0


def _next_queued_run(conversation_id: str):
    """Return the oldest Queued Agent Run name for a conversation, or None (see queued_run_filters)."""
    return frappe.db.get_value(
        "Agent Run",
        filters=queued_run_filters(conversation_id),
        fieldname="name",
        order_by="sequence asc, creation asc",
    )


def _has_queued_runs(conversation_id: str, exclude_run_id: str = None) -> bool:
    filters = {"conversation": conversation_id, "status": "Queued"}
    if exclude_run_id:
        filters["name"] = ("!=", exclude_run_id)
    return bool(frappe.db.exists("Agent Run", filters))


def _enqueue_drain(conversation_id: str):
    """Wake a drainer for this conversation. Safe to call repeatedly."""
    enqueue_job(
        "agent_run_interactive",
        "huf.ai.agent.integration._run_queued_agent",
        timeout=_QUEUE_LOCK_TTL,
        is_async=True,
        pool=_pool_for_agent(frappe.db.get_value(
            "Agent Run", {"conversation": conversation_id, "status": "Queued"}, "agent")),
        conversation_id=conversation_id,
    )


def _reset_run_to_queued(run_id: str, error_message: str = None):
    """Recover a run that was lost by a dead worker."""
    try:
        values = {"status": "Queued"}
        if error_message:
            values["error_message"] = error_message
        frappe.db.set_value("Agent Run", run_id, values, update_modified=True)
        frappe.db.commit()
    except Exception as exc:  # top-level recovery helper
        frappe.logger("huf").debug(f"Failed to reset run {run_id} to queued: {exc!s}")


class _RunHeartbeat:
    """Keep the conversation lock alive while a run executes."""

    def __init__(self, lock_key: str, interval: int = _QUEUE_HEARTBEAT_INTERVAL, on_beat=None):
        self.lock_key = lock_key
        self.on_beat = on_beat  # extra renewal (pool admission membership)
        self.interval = interval
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def _loop(self):
        while not self._stop.wait(self.interval):
            try:
                frappe.cache().expire(self.lock_key, _QUEUE_LOCK_TTL)
                if self.on_beat:
                    self.on_beat()
            except Exception as exc:  # worker-thread heartbeat: must never kill the heartbeat thread
                frappe.logger("huf").debug(f"Lock heartbeat renewal failed for {self.lock_key}: {exc!s}")


def _begin_desktop_job_budget(conversation_id):
    try:
        from huf.ai.desktop.executor import begin_job_budget

        begin_job_budget(conversation_id)
    except Exception as exc:  # advisory accounting: never blocks the drain
        frappe.logger("huf").debug(f"Desktop job budget start failed for {conversation_id}: {exc!s}")


def _end_desktop_job_budget(conversation_id):
    try:
        from huf.ai.desktop.executor import end_job_budget

        end_job_budget(conversation_id)
    except Exception as exc:
        frappe.logger("huf").debug(f"Desktop job budget end failed for {conversation_id}: {exc!s}")


def _desktop_run_requeue_block(run_id):
    """Why a stale run must NOT be re-queued, or None when re-queueing is safe.

    Only a run pinned to Huf Desktop is affected. Fails CLOSED: if the desktop ledger
    cannot be read (Redis error) the run is treated as possibly changed and is not re-run.
    """
    try:
        pinned = _run_is_desktop_pinned(run_id)
    except Exception as exc:
        frappe.logger("huf").warning(f"Could not read runtime context of {run_id}: {exc!s}")
        return _(
            "Worker heartbeat lost and the run could not be inspected; it was not re-run "
            "automatically. Send the request again."
        )
    if not pinned:
        return None
    try:
        from huf.ai.desktop.executor import run_executed_mutations

        if run_executed_mutations(run_id):
            return _(
                "Worker heartbeat lost after this run had already changed the desktop "
                "workspace; it was not re-run automatically. Send the request again."
            )
    except Exception as exc:
        frappe.logger("huf").warning(f"Desktop ledger check failed for {run_id}: {exc!s}")
        return _(
            "Worker heartbeat lost and the desktop call ledger could not be read, so it is unknown "
            "whether this run already changed the desktop workspace; it was not re-run "
            "automatically. Send the request again."
        )
    return None


def _run_is_desktop_pinned(run_id) -> bool:
    raw = frappe.db.get_value("Agent Run", run_id, "runtime_context")
    if not raw:
        return False
    ctx = raw if isinstance(raw, dict) else frappe.parse_json(raw)
    return bool(isinstance(ctx, dict) and ctx.get("desktop"))


def _run_queued_agent(lock_attempt=0, **kwargs):
    """Background drainer for a single conversation.

    Acquires the conversation-scoped execution lock and processes every queued
    run for this conversation in strict sequence order. If another drainer
    already holds the lock, this job exits immediately — the holder will drain
    everything. After releasing the lock, a final re-check enqueues a sweeper
    in case a run was submitted during the final SELECT.
    """
    conversation_id = kwargs.get("conversation_id")
    if not conversation_id:
        return

    lock_key = _conversation_lock_key(conversation_id)

    if not frappe.cache().set(lock_key, 1, ex=_QUEUE_LOCK_TTL, nx=True):
        # Another worker is draining this conversation; it will pick up all
        # queued runs including any submitted while this job was waiting.
        return

    last_result = None
    deferred = False
    # One RQ job (timeout _QUEUE_LOCK_TTL) drains every queued run of the conversation: the
    # runs share one desktop wait budget so together they cannot reach the job timeout.
    _begin_desktop_job_budget(conversation_id)
    try:
        while True:
            run_id = _next_queued_run(conversation_id)
            if not run_id:
                break
            run_doc = frappe.get_doc("Agent Run", run_id)
            if run_doc.status != "Queued":
                continue
            # A guest run was authorised when it was queued; the worker keeps the Guest identity.
            guest_run.mark_guest_run(run_doc.agent)
            last_result = _drain_run(run_doc, lock_key)
            if last_result is _POOL_DEFERRED:
                # Pool at capacity: leave the run Queued; a finishing pooled run
                # (or the recovery scheduler) wakes it. Do not spin or re-enqueue.
                deferred = True
                return None
        return last_result
    except Exception:
        # Background queue drainer boundary: log full traceback.
        frappe.log_error(f"Conversation drainer failed: {frappe.get_traceback()}", "Huf")
    finally:
        _end_desktop_job_budget(conversation_id)
        try:
            frappe.cache().delete(lock_key)
        except Exception as exc:
            # Defensive finally cleanup: must not suppress the original exception.
            frappe.logger("huf").debug(f"Cache lock delete failed: {exc!s}")
        # Re-check after releasing lock. If a submit happened between our last
        # SELECT and the delete, enqueue a sweeper so the run is not orphaned.
        try:
            if not deferred and _has_queued_runs(conversation_id):
                _enqueue_drain(conversation_id)
        except Exception as exc:
            # Defensive finally cleanup: must not suppress the original exception.
            frappe.logger("huf").warning(f"Post-release drain enqueue failed for {conversation_id}: {exc!s}")


def _drain_run(run_doc, lock_key: str):
    """Execute a single queued run while keeping the conversation lock alive."""
    from huf.ai.run_control import CANCELLED_BY_USER, is_run_cancelled

    if is_run_cancelled(run_doc.name):
        # The user pressed Stop while this run was still queued: never execute it.
        if not _guarded_fail_queued_run(run_doc.name, CANCELLED_BY_USER):
            _fail_queued_run(run_doc.name, CANCELLED_BY_USER)
        return None
    from huf.ai.runtime import admission as _adm
    from huf.ai.runtime.dispatcher import defer_to_runner
    from huf.ai.runtime.pools import admit_run, quota_error, wake_waiting

    if defer_to_runner(run_doc.agent):
        return _POOL_DEFERRED  # T01-PR8: a runner of this pool claims it

    outcome, pool = admit_run(run_doc.name, run_doc.agent, getattr(run_doc, "owner", None))
    if outcome == _adm.WAIT:
        return _POOL_DEFERRED
    if outcome == _adm.QUOTA:
        _fail_queued_run(run_doc.name, quota_error(pool))
        return None
    tenant = getattr(run_doc, "owner", None) or "Guest"
    leased = _begin_run_attempt(run_doc.name, pool)

    def _on_beat():
        if pool:
            _adm.refresh(pool.name, run_doc.name, tenant)
        if leased:
            from huf.ai.runtime.leases import renew

            renew(run_doc.name)

    heartbeat = _RunHeartbeat(lock_key, on_beat=_on_beat if (pool or leased) else None)
    heartbeat.start()
    try:
        context = frappe.parse_json(run_doc.runtime_context or "{}")
        execution_kwargs = _build_execution_kwargs(run_doc, context)
        if isinstance(context, dict) and context.get("desktop"):
            # A run executed again must not repeat desktop calls that already ran.
            try:
                from huf.ai.desktop.executor import begin_run_attempt

                begin_run_attempt(run_doc.name)
            except Exception as exc:
                frappe.logger("huf").debug(f"Desktop run attempt start failed for {run_doc.name}: {exc!s}")

        prompt = execution_kwargs.get("prompt")
        if (
            prompt
            and not str(prompt).startswith("[SILENT_TRIGGER]")
            and not execution_kwargs.get("skip_user_message")
        ):
            if not frappe.db.exists("Agent Message", {"agent_run": run_doc.name, "role": "user"}):
                conv_manager = ConversationManager(
                    agent_name=execution_kwargs.get("agent_name"),
                    channel=execution_kwargs.get("channel_id"),
                    external_id=execution_kwargs.get("external_id"),
                )
                conversation = frappe.get_doc("Agent Conversation", run_doc.conversation)
                conv_manager.add_message(
                    conversation,
                    "user",
                    prompt,
                    execution_kwargs.get("provider"),
                    execution_kwargs.get("model"),
                    execution_kwargs.get("agent_name"),
                    run_doc.name,
                )
                safe_commit()
        else:
            _link_preexisting_user_message(run_doc.conversation, run_doc.name)
            safe_commit()

        result = _execute_agent_run(**execution_kwargs)
        return result
    except Exception as e:
        # Worker thread boundary: ensure the queued run is marked failed and logged.
        _fail_queued_run(run_doc.name, str(e))
        try:
            _emit_run_lifecycle_event(
                run_doc,
                SimpleNamespace(name=run_doc.conversation),
                "failed",
                {"error": str(e)},
            )
        except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
                frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as exc:
            # Non-critical lifecycle event notification.
            frappe.logger("huf").debug(f"Failed-run lifecycle event emission failed for {run_doc.name}: {exc!s}")
        frappe.log_error(f"Queued agent run failed: {frappe.get_traceback()}", "Huf")
    finally:
        heartbeat.stop()
        if leased:
            try:
                from huf.ai.runtime.leases import release

                release(run_doc.name)
            except Exception as exc:  # an expired lease is reclaimed by recovery anyway
                frappe.logger("huf").debug(f"Lease release failed for {run_doc.name}: {exc!s}")
        if pool:
            _adm.release(pool.name, run_doc.name, tenant)
            try:
                wake_waiting(pool.name)
            except Exception as exc:  # advisory wake-up: the recovery scheduler is the backstop
                frappe.logger("huf").debug(f"Pool wake-up failed for {pool.name}: {exc!s}")


def _conversation_owner(conversation_id):
    """Owner of an Agent Conversation, or None when unknown (never raises)."""
    if not conversation_id:
        return None
    try:
        return frappe.db.get_value("Agent Conversation", conversation_id, "owner")
    except Exception:
        return None


def _build_execution_kwargs(run_doc, context: dict):
    """Reconstruct execution kwargs from the persisted run doc + runtime context."""
    return {
        "agent_name": run_doc.agent,
        "run_id": run_doc.name,
        "conversation_id": run_doc.conversation,
        "prompt": run_doc.prompt,
        "provider": run_doc.provider,
        "model": run_doc.model,
        "channel_id": context.get("channel_id"),
        "external_id": context.get("external_id"),
        "response_format": context.get("response_format"),
        "prompt_template": context.get("prompt_template"),
        "prompt_version": context.get("prompt_version"),
        "resolved_prompt_template": context.get("resolved_prompt_template"),
        "parent_conversation_id": context.get("parent_conversation_id"),
        "invoked_by_agent": context.get("invoked_by_agent"),
        "prompt_cache_options": context.get("prompt_cache_options"),
        "files": context.get("files"),
        "skip_user_message": context.get("skip_user_message", False),
        "desktop_ctx": _desktop_ctx_from_runtime_context(
            context,
            run_owner=getattr(run_doc, "owner", None),
            conversation_owner=_conversation_owner(getattr(run_doc, "conversation", None)),
            conversation_id=getattr(run_doc, "conversation", None),
            run=run_doc,
        ),
    }


def _fail_queued_run(run_id, error_message):
    """Mark a queued Agent Run as failed without losing the error."""
    try:
        if run_id:
            frappe.db.set_value("Agent Run", run_id, {
                "status": "Failed",
                "error_message": error_message,
            }, update_modified=True)
            frappe.db.commit()
    except Exception as exc:  # top-level recovery helper
        frappe.logger("huf").warning(f"Failed to mark run {run_id} as Failed: {exc!s}")


def recover_stalled_agent_runs():
    """Scheduler entry point: recover runs left behind by crashed workers.

    Runs marked ``Started`` whose lock has disappeared are reset to ``Queued``
    and re-drained. ``Queued`` runs that have been pending without an active
    lock are also re-drained. Live runs are protected by the heartbeat, which
    keeps the Redis lock alive.
    """
    _sweep_runtime_pools()
    from huf.ai.runtime import leases as _leases

    if _leases.enabled():
        try:  # T01-PR4: leased runs are recovered by lease expiry + retry policy
            _leases.recover_expired(on_requeue=_enqueue_drain)
        except Exception as exc:
            frappe.logger("huf").warning(f"Lease recovery failed: {exc!s}")
    try:
        # Stale Started runs: if the worker is alive, it still holds the lock.
        # Group in Python rather than in the query so EVERY stale Started run
        # in a conversation is reset — grouping in SQL would recover only one
        # run per conversation per tick and leave the rest stuck.
        started_cutoff = add_to_date(now_datetime(), seconds=-_QUEUE_LOCK_TTL)
        stale_started = frappe.db.get_all(
            "Agent Run",
            filters={"status": "Started", "modified": ("<", started_cutoff)},
            fields=["name", "conversation", "lease_owner"],
        )
        stale_by_conversation = {}
        for run in stale_started:
            if run.get("lease_owner") and _leases.enabled():
                continue  # leased: handled by lease expiry above, never by lock heuristics
            stale_by_conversation.setdefault(run.conversation, []).append(run)

        drained_conversations = set()
        for conversation, conversation_runs in stale_by_conversation.items():
            lock_key = _conversation_lock_key(conversation)
            try:
                ttl = frappe.cache().ttl(lock_key)
            except (RuntimeError, TypeError, ValueError, AttributeError):
                ttl = None
            if ttl and ttl > 0:
                continue
            for run in conversation_runs:
                from huf.ai.run_control import CANCELLED_BY_USER, is_run_alive, is_run_cancelled
                if is_run_alive(run.name):
                    continue  # a live direct stream owns it
                if is_run_cancelled(run.name):
                    # Never re-run a run the user stopped.
                    _fail_queued_run(run.name, CANCELLED_BY_USER)
                    continue
                block = _desktop_run_requeue_block(run.name)
                if block:
                    # Re-running would repeat writes / commands already applied on the user's
                    # machine (the model would re-issue them under new tool_call ids), or we
                    # cannot tell (fail closed).
                    _fail_queued_run(run.name, block)
                    continue
                _reset_run_to_queued(run.name, _("Worker heartbeat lost; run recovered to queue."))
            # Also wakes the drainer for runs queued behind a failed one (no-op when none).
            _enqueue_drain(conversation)
            drained_conversations.add(conversation)

        # Orphaned Queued runs: a run that has been Queued for longer than the
        # sweep interval without an active lock probably lost its wake-up job.
        # One drain per conversation is enough (the drain is idempotent), so
        # no grouping needed here — drained_conversations dedupes repeats.
        queued_cutoff = add_to_date(now_datetime(), seconds=-_QUEUE_ORPHANED_QUEUED_AGE)
        # Runs older than huf_stale_queued_hours are left for sweep_dead_queued_runs to fail,
        # instead of being re-drained forever.
        from huf.ai.run_control import get_stale_queued_hours
        dead_cutoff = add_to_date(now_datetime(), hours=-get_stale_queued_hours())
        orphaned = frappe.db.get_all(
            "Agent Run",
            filters={"status": "Queued", "modified": ("between", [dead_cutoff, queued_cutoff])},
            fields=["name", "conversation"],
        )
        for run in orphaned:
            if run.conversation in drained_conversations:
                continue
            lock_key = _conversation_lock_key(run.conversation)
            try:
                ttl = frappe.cache().ttl(lock_key)
            except (RuntimeError, TypeError, ValueError, AttributeError):
                ttl = None
            if ttl and ttl > 0:
                continue
            _enqueue_drain(run.conversation)
            drained_conversations.add(run.conversation)
    except Exception:
        # Scheduler entry point / top-level recovery helper: log full traceback.
        frappe.log_error(f"Agent run recovery failed: {frappe.get_traceback()}", "Huf")


_GENERIC_STREAM_ERROR = "The request could not be completed. Please try again."


_PUBLIC_MESSAGE_MAX_LEN = 300

_DESKTOP_ERROR_MESSAGES = {
    "permission_denied": "Only the owner of a desktop-hosted conversation can run it.",
    "desktop_offline": "The desktop is offline. This conversation runs only on that desktop.",
    "workspace_changed": "The desktop has a different workspace open. Rebind this conversation to continue.",
    "remote_disabled": "Remote control is turned off for this desktop or agent.",
}


def _bounded_public_message(text) -> str:
    """Single-line, control-char-free, length-capped form of an already-curated message."""
    import re

    if not isinstance(text, str):
        return ""
    cleaned = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", text)).strip()
    if len(cleaned) > _PUBLIC_MESSAGE_MAX_LEN:
        cleaned = cleaned[: _PUBLIC_MESSAGE_MAX_LEN - 1].rstrip() + "\u2026"
    return cleaned


def _client_safe_desktop_error(desktop_error: dict) -> str:
    """Client text for a desktop resolution error: curated per code, never interpolated text."""
    err = desktop_error or {}
    if err.get("code") == "remote_disabled":
        # Which switch is off is curated (fixed strings in desktop_sessions), never interpolated user text.
        from huf.ai.desktop.sessions import REMOTE_DISABLED_MESSAGE

        disabled_by = err.get("disabled_by")
        specific = REMOTE_DISABLED_MESSAGE.get(disabled_by) if isinstance(disabled_by, str) else None
        if specific:
            return specific
    return _DESKTOP_ERROR_MESSAGES.get(err.get("code")) or _GENERIC_STREAM_ERROR


def _client_safe_error(e: Exception) -> str:
    """Message safe to send to a stream client; full detail goes to frappe.log_error."""
    # Subclasses such as DuplicateEntryError/LinkExistsError embed DB keys or document names: only the base
    # user-facing types are passed through, everything else gets the generic text.
    # Explicit allowlist of huf's own deliberately user-visible typed errors (exact types).
    from huf.ai.run_budget import RunBudgetExceeded

    if isinstance(e, ProviderUnavailableError):
        # public_message must be curated text from the provider layer (log_message stays server-side);
        # still defend in depth: drop control chars/newlines and cap the length.
        return _bounded_public_message(getattr(e, "public_message", None)) or _GENERIC_STREAM_ERROR
    if type(e) in (
        frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError, RunBudgetExceeded,
        AIDisabled,
    ):
        msg = str(e)
        if msg:
            return msg
    return _GENERIC_STREAM_ERROR


def _sanitize_error_chunk(chunk: dict, raw_error: str) -> dict:
    """Make a provider error chunk client-safe in place.

    Producers set `public: True` only on text written deliberately for the user. Unmarked text that was
    not already replaced by a curated message is raw provider text: log it server-side, send the generic one.
    The marker itself never reaches the client.
    """
    is_public = bool(chunk.pop("public", False))
    if chunk.get("error") == raw_error and not is_public:
        frappe.log_error(f"Agent stream error chunk: {raw_error}", "Huf Streaming")
        chunk["error"] = _GENERIC_STREAM_ERROR
    return chunk


def _abandon_unsaved_run(run_name, err) -> None:
    """Mark a run whose user message never committed as Failed and free its idempotency key."""
    try:
        frappe.log_error(
            title="Agent Run abandoned (user message not persisted)",
            message=f"Run {run_name}: {type(err).__name__}: {err}",
        )
    except Exception:
        pass
    try:
        frappe.db.rollback()
        frappe.db.set_value(
            "Agent Run", run_name,
            {"status": "Failed", "error_message": _GENERIC_STREAM_ERROR, "idempotency_key": None},
            update_modified=False,
        )
        frappe.db.commit()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Agent Run abandon failed")


async def run_agent_stream(*args, **kwargs):
    """Streaming run. Error chunks carry ``message_saved``: True once the Agent Run and
    user message were committed (a retry would duplicate it), False for rejections
    raised before that point."""
    state = {"message_saved": False}
    agen = _run_agent_stream_impl(*args, _huf_stream_state=state, **kwargs)
    previous_budget = peek_current_budget()
    try:
        while True:
            # SSE consumers pull each chunk in a new task, which starts from the caller's context:
            # the run's budget has to be set again before every step.
            if state.get("budget"):
                set_current_budget(state["budget"])
            try:
                chunk = await agen.__anext__()
            except StopAsyncIteration:
                break
            if isinstance(chunk, dict) and chunk.get("type") == "error":
                chunk = {**chunk, "message_saved": state["message_saved"]}
            yield chunk
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Agent Stream Error")
        yield {"type": "error", "error": _client_safe_error(e), "message_saved": state["message_saved"]}
    finally:
        # Propagate aclose()/cancellation so the impl's salvage `finally` still runs.
        try:
            await agen.aclose()
        finally:
            set_current_budget(previous_budget)


async def _run_agent_stream_impl(
    agent_name: str,
    prompt: str,
    provider: str = None,
    model: str = None,
    channel_id: str = None,
    external_id: str = None,
    conversation_id: str = None,
    create_new: bool = False,
    prompt_template: str = None,
    prompt_version = None,
    parent_conversation_id: str = None,
    invoked_by_agent: str = None,
    prompt_cache_options=None,
    skip_user_message: bool = False,
    files=None,
    project: str = None,
    client_idempotency_key: str = None,
    desktop_executor_id: str = None,
    desktop_lease_secret: str = None,
    tools_enabled=True,
    _huf_stream_state: dict = None,
):
    """
    Streaming version of run_agent_sync.

    Yields chunks of the agent's response as they arrive from the LLM.
    Uses the same conversation management and run tracking as run_agent_sync.

    Args:
        agent_name: Name of the agent to run
        prompt: User prompt
        provider: Provider name
        model: Model name
        channel_id: Channel identifier (default: "api")
        external_id: External identifier for conversation tracking
        conversation_id: Optional conversation ID to continue

    Yields:
        dict: Streaming chunks with structure:
            - type: "delta" | "complete" | "tool_call" | "error"
            - content: str (for delta)
            - full_response: str (accumulated response)
            - tool_call: dict (for tool_call type)
            - error: str (for error type)
    """
    files = _normalize_files(files)
    if not agent_name or not prompt:
        yield {
            "type": "error",
            "error": "Both agent_name and prompt are required"
        }
        return

    if not channel_id:
        channel_id = "sse_stream"

    try:
        # 0. Load the agent, keeping "doesn't exist" and "exists but Guest
        # isn't allowed" indistinguishable to a Guest caller (same generic
        # error) so agent names can't be enumerated by exception type.
        try:
            agent_doc = frappe.get_doc("Agent", agent_name)
        except frappe.DoesNotExistError:
            agent_doc = None
        if agent_doc is None or (frappe.session.user == "Guest" and not agent_doc.allow_guest):
            yield {
                "type": "error",
                "error": "Agent not found or access denied."
            }
            return

        # 0b. Disabled agents cannot run
        if agent_doc.disabled:
            yield {
                "type": "error",
                "error": f"Agent '{agent_name}' is disabled."
            }
            return

        # 1. Guest + Permission Check (User/Role binding)
        try:
            assert_agent_access(agent_doc, user=frappe.session.user)
            guest_run.mark_guest_run(agent_name)
        except frappe.PermissionError as e:
            yield {
                "type": "error",
                "error": _client_safe_error(e) if str(e) else "You are not authorized to use this agent."
            }
            return

        # 1b. Capability check for logged-in users
        if frappe.session.user != "Guest" and not has_agent_run_capability(frappe.session.user, agent_doc):
            yield {
                "type": "error",
                "error": "You are not authorized to use this agent."
            }
            return

        # Validate agent allows chat (for streaming UI)
        if not agent_doc.allow_chat:
            yield {
                "type": "error",
                "error": f"Agent '{agent_name}' does not allow chat/streaming. Enable 'Allow Chat' in agent settings."
            }
            return

        # Kill switch and spend cap, checked before anything is written.
        try:
            budget = RunBudget.from_agent(agent_doc)
            check_stream_spend(budget, agent_doc, frappe.session.user == "Guest", model, provider)
        except RunBudgetExceeded as e:
            yield {"type": "error", "error": _client_safe_error(e)}
            return
        _refusal = _admission_refusal(agent_name, None, None, conversation_id, client_idempotency_key)
        if _refusal:
            yield {"type": "error", "error": _refusal}
            return
        set_current_budget(budget)
        if _huf_stream_state is not None:
            _huf_stream_state["budget"] = budget

        conv_manager = ConversationManager(
            agent_name=agent_name,
            channel=channel_id,
            external_id=external_id
        )

        if create_new or not agent_doc.persist_conversation:
            conversation = conv_manager.create_new_conversation(
                title=f"Streaming chat with {agent_name}",
                project=project
            )
            # Tools-off new chat: the flag must be on the row before the run is built
            # (AgentManager reads it), so the very first run has zero tools. Only a
            # conversation created here (owned by the caller) is touched; follow-ups
            # change it through set_conversation_tools_enabled (owner-checked).
            if not _is_truthy(tools_enabled):
                frappe.db.set_value("Agent Conversation", conversation.name, "tools_enabled", 0)
        else:
            conversation = conv_manager.get_or_create_conversation(
                title=f"Streaming chat with {agent_name}",
                conversation_id=conversation_id,
                project=project
            )

        # Model Validation
        # if conversation.model:
        #     if conversation.model != model:
        #          yield {
        #              "type": "error",
        #              "error": f"Agent model has changed from {conversation.model} to {model}. Please start a new conversation."
        #          }
        #          return
        # else:
        # Resolve prompt template
        resolved_prompt_template = prompt_template
        if not resolved_prompt_template:
            if agent_doc.get("prompt_mode", "Local") == "Local":
                resolved_prompt_template = None
            else:
                resolved_prompt_template = getattr(agent_doc, "agent_prompt", None)

        if resolved_prompt_template and prompt_version:
            prompt_data = frappe.db.get_value("Agent Prompt", resolved_prompt_template, ["prompt_group", "version"], as_dict=True)
            if prompt_data and prompt_data.prompt_group and prompt_data.version != int(prompt_version):
                exact_match = frappe.db.get_value("Agent Prompt", {"prompt_group": prompt_data.prompt_group, "version": int(prompt_version)}, "name")
                if exact_match:
                    resolved_prompt_template = exact_match

        # Guests may not override the agent's configured provider/model
        if frappe.session.user == "Guest":
            provider = None
            model = None

        model_selection_context = {}  # filled by Model Routing (IP §12)
        resolved_provider, resolved_model, resolved_model_name = _resolve_effective_model(
            agent_doc,
            model=model,
            provider=provider,
            route=True,
            user=frappe.session.user,
            conversation=conversation.name,
            request_text=prompt,
            selection_context=model_selection_context,
        )
        try:
            check_stream_spend(budget, agent_doc, False, resolved_model, resolved_provider)
        except RunBudgetExceeded as e:
            yield {"type": "error", "error": _client_safe_error(e)}
            return

        # Subscription CLI passthrough: queue + drain under the sync path's lock.
        from huf.ai.subscription.executor import is_subscription_cli_provider
        if is_subscription_cli_provider(resolved_provider):
            async for chunk in run_subscription_stream_interim(**locals()):
                yield chunk
            return

        # Persist the effective model override on the conversation so subsequent
        # turns in the same chat continue using it unless explicitly changed again.
        if conversation.model != resolved_model:
            frappe.db.set_value("Agent Conversation", conversation.name, "model", resolved_model)

        context_strategy = agent_doc.context_strategy or "Summarize"
        history_limit = agent_doc.history_limit or 20
        fetch_limit = history_limit + 10

        history = conv_manager.get_conversation_history(conversation.name, limit=fetch_limit, include_images=True)
        history = _history_without_pending_user_turn(history, skip_user_message)
        history = compact_history(agent_doc, conversation.name, history, agent_name=agent_name, agent_run=None)

        if client_idempotency_key:
            # Mirror run_agent_sync's dedupe: a retried streaming request for
            # the same conversation must reuse the prior run rather than
            # starting a second one.
            existing_run_name = frappe.db.get_value(
                "Agent Run",
                {"conversation": conversation.name, "idempotency_key": client_idempotency_key},
                "name",
            )
            if existing_run_name:
                existing_run = frappe.get_doc("Agent Run", existing_run_name)
                yield {
                    "type": "duplicate_request",
                    "success": True,
                    "status": existing_run.status,
                    "response": existing_run.response if existing_run.status == "Success" else None,
                    "agent_run_id": existing_run.name,
                    "conversation_id": existing_run.conversation,
                }
                return

        # Create Agent Run document
        if not guest_run.may("Agent Run", "create"):
            yield {
                "type": "error",
                "error": "You do not have permission to create an Agent Run."
            }
            return

        run_doc_data = {
            "doctype": "Agent Run",
            "agent": agent_name,
            "status": "Started",
            "execution_mode": "stream",
            "conversation": conversation.name,
            "prompt": prompt,
            "prompt_template": resolved_prompt_template,
            "model": resolved_model,
            "provider": resolved_provider,
            "model_selection_source": model_selection_context.get("model_selection_source", "agent_default"),
            "budget_deadline_at": budget.deadline_at,
            "budget_depth": budget.current_depth,
            "budget_ancestry": frappe.as_json(budget.ancestry),
            "budget_spend_usd": budget.spend_so_far_usd,
        }
        if client_idempotency_key:
            run_doc_data["idempotency_key"] = client_idempotency_key

        # Resolve the optional desktop executor once at run start and pin it on
        # the run (tool handlers verify the run's pinned executor).
        desktop_ctx, desktop_status, desktop_error = _resolve_desktop_for_run(
            agent_doc, conversation, desktop_executor_id, desktop_lease_secret
        )
        if desktop_error:
            yield {"type": "error", "error": _client_safe_desktop_error(desktop_error), "code": desktop_error["code"], **{
                k: v for k, v in desktop_error.items() if k in ("last_seen", "host_device_id", "host_label")
            }}
            return
        stream_runtime_context = None
        if desktop_ctx:
            # Written unsigned, then signed bound to the inserted run (name/creation exist only
            # after insert), exactly like the queued path: the tool handlers verify the pin FOR
            # THIS RUN, so a run-less signature never verifies and every call would go remote.
            stream_runtime_context = {
                "desktop": _desktop_runtime_context(desktop_ctx, conversation.name, sign=False)
            }
            run_doc_data["runtime_context"] = frappe.as_json(stream_runtime_context)

        run_doc = frappe.get_doc(run_doc_data)
        guest_run.allow_write(run_doc).insert()
        # Retry-safety: claim_desktop_pin commits the Agent Run (the pin protocol needs the
        # signed pin + consumed marker durable before any tool call). If anything fails after
        # that commit but before the user message is committed, message_saved stays False
        # (no message exists), so the desktop may retry: we therefore mark the orphan run
        # Failed and release its idempotency key so the retry starts a clean second run
        # instead of hitting the duplicate_request path on the failed one. Pin order/claim
        # semantics are unchanged.
        try:
            if stream_runtime_context:
                _sign_run_desktop_pin(run_doc, stream_runtime_context, conversation.name)
                if desktop_ctx.get("origin") == "desktop":
                    # This request executes the run itself: it is the one execution allowed to use
                    # the pin's desktop origin (tool handlers check holds_pin_claim).
                    from huf.ai.desktop.executor import claim_desktop_pin

                    claim_desktop_pin(run_doc.name)
            if not skip_user_message:
                conv_manager.add_message(conversation, "user", prompt, resolved_provider, resolved_model, agent_name, run_doc.name)
            else:
                _link_preexisting_user_message(conversation.name, run_doc.name)
            run_doc.db_set("start_time", now_datetime())
            safe_commit()
        except Exception as _persist_err:
            _abandon_unsaved_run(run_doc.name, _persist_err)
            raise
        # Mark the committed run live right away so a Stop during startup (pin claim, history load,
        # tool prep) takes the cooperative path instead of being finalized as not-live.
        touch_run_alive(run_doc.name)
        # Tools (knowledge_search citations, handoff, ...) resolve the active run from this flag,
        # exactly as the direct/queued path sets it.
        frappe.flags.huf_current_agent_run_id = run_doc.name
        if _huf_stream_state is not None:
            # The Agent Run and user message are now committed: any later error chunk
            # means the message was delivered, so a client retry would duplicate it.
            _huf_stream_state["message_saved"] = True

        # First chunk after the run row commits: lets the client record the run id before any provider
        # output so Stop can cancel the run even while it is still "thinking".
        yield {
            "type": "run_started",
            "agent_run_id": run_doc.name,
            "conversation_id": conversation.name,
        }

        if desktop_status is not None:
            yield {"type": "desktop_tools", **desktop_status}

        _blocked = input_blocked_message(agent_doc, prompt, agent_name=agent_name, run_doc=run_doc, conversation=conversation)
        if _blocked:
            yield finish_blocked_run_stream(conv_manager, conversation, run_doc, _blocked, provider=resolved_provider, model=resolved_model, agent_name=agent_name)
            return

        # Update agent stats
        total_runs, last_run_time = live_run_stats(agent_name)

        frappe.db.set_value("Agent", agent_name, {
            "total_run": total_runs,
            "last_run": last_run_time
        },update_modified=False)
        safe_commit()

        manager = AgentManager(
            agent_name,
            provider_override=resolved_provider,
            model_override=resolved_model,
            conversation_id=conversation.name,
            desktop_ctx=desktop_ctx,
            agent_run_id=run_doc.name,
            request_text=prompt,
        )

        if manager.tool_setup_warnings:
            run_doc.db_set(
                "tool_setup_warnings", "; ".join(manager.tool_setup_warnings), update_modified=False
            )

        if (prompt_template or prompt_version) and resolved_prompt_template:
            manager.agent_doc.update({
                "prompt_mode": "Template",
                "agent_prompt": resolved_prompt_template,
                "prompt_version_locked": 0
            })

        agent = manager.create_agent(memory_query=prompt, conversation_id=conversation.name)

        resolved_prompt_cache = _resolve_prompt_cache_options(channel_id, prompt_cache_options)

        tool_call_message_map = {}  # call_id -> Agent Message name (used by streaming provider)

        context = {
            "channel": channel_id,
            "external_id": external_id,
            "conversation_history": history,
            "agent_name": agent_name,
            "conversation_id": conversation.name,
            "agent_run_id": run_doc.name,
            "prompt_cache_options": resolved_prompt_cache,
            "_tool_call_message_map": tool_call_message_map,
            "files": files,
            "request_text": prompt,
        }

        stored_summary = conv_manager.get_stored_summary(conversation.name)

        if context_strategy == "Summarize":
            if stored_summary:
                history = [{"role": "system", "content": f"Context Summary: {stored_summary}"}] + history
        elif context_strategy == "FIFO":
            if len(history) > history_limit:
                history = safe_history_slice(history, history_limit)


        if agent_doc.enable_conversation_data and getattr(agent_doc, "inject_conversation_data", 1) and conversation.conversation_data:
             try:
                data_snapshot = json.loads(conversation.conversation_data)
                # Filter to only show name/value to save tokens, excluding hidden/non-injected variables
                simplified_items = {}
                for item in data_snapshot.get("items", []):
                    if item.get("auto_inject") is False or item.get("inject_mode") == "hidden":
                        continue
                    simplified_items[item["name"]] = item["value"]

                if simplified_items:
                    data_msg = f"CURRENT MEMORY STATE (Conversation Data): {json.dumps(simplified_items, ensure_ascii=False)}"
                    insert_idx = 0
                    for i, m in enumerate(history):
                        if m.get("role") != "system":
                            insert_idx = i
                            break
                    if insert_idx == 0 and history and history[0].get("role") == "system":
                         insert_idx = 1

                    history.insert(insert_idx, {"role": "system", "content": data_msg})
             except (json.JSONDecodeError, TypeError, KeyError) as e:
                 frappe.logger("huf").warning(
                     f"Skipped conversation_data memory snapshot for conversation "
                     f"{conversation.name}: {e}"
                 )

        knowledge_context = None
        try:
            knowledge_context = build_knowledge_context(
                agent_name=agent_name,
                user_query=prompt,
                max_tokens=agent_doc.max_knowledge_tokens or 4000,
                agent_doc=agent_doc,
            )
        except (ImportError, ValueError, TypeError, KeyError, AttributeError, RuntimeError,
                frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError):
            # Abort the stream instead of continuing with partial state.
            # Mandatory knowledge context is required for this agent; failing here
            # prevents inconsistent tool-call messages from being committed later.
            error_msg = _("Failed to build knowledge context for this agent run.")
            frappe.log_error(
                frappe.get_traceback(),
                "Knowledge context build failed — aborting agent stream"
            )
            frappe.db.set_value("Agent Run", run_doc.name, {
                "status": "Failed",
                "error_message": error_msg,
                "end_time": now_datetime(),
            }, update_modified=True)
            transaction_checkpoint(reason="agent_streaming_progress")
            yield {
                "type": "error",
                "error": error_msg,
            }
            return

        base_prompt = f"""
            Current user message:
            {prompt}
        """

        if knowledge_context and knowledge_context.get("skipped_sources"):
            run_doc.db_set("knowledge_sources_skipped", json.dumps(knowledge_context["skipped_sources"]))

        if knowledge_context and knowledge_context.get("context_text"):
            enhanced_prompt = inject_knowledge_context(base_prompt, knowledge_context)

            if knowledge_context.get("sources_used"):
                run_doc.db_set({
                    "knowledge_sources_used": json.dumps(knowledge_context["sources_used"]),
                    "chunks_injected": len(knowledge_context.get("chunks_used", []))
                })
        else:
            enhanced_prompt = base_prompt

        from huf.ai.context_segments import (
        	compute_prefix_breakpoints,
        	compute_segment_tokens,
        	compute_tools_breakdown,
        	reconcile_composition,
        )
        segment_tokens = compute_segment_tokens(
            agent_doc, agent, resolved_model_name, resolved_provider, history, knowledge_context, prompt
        )

        # Opt-in only -- off unless a site operator sets
        # huf_retain_system_prompts_enabled in site_config. See
        # huf/ai/system_prompt_retention.py for why this defaults off (D15).
        from huf.ai.system_prompt_retention import maybe_snapshot_system_prompt
        maybe_snapshot_system_prompt(
            run_doc.name, agent_name, conversation.name, getattr(agent, "instructions", None)
        )

        # Serialize tools for prefix fingerprinting
        try:
            tools_schema = serialize_tools(getattr(agent, "tools", None) or [])
        except Exception as e:
            tools_schema = None
            frappe.logger("huf").warning(
                f"Failed to serialize tools for prefix fingerprinting (stream, agent={agent_name}): {e!s}"
            )

        # Get static prefix and latest user message for prefix fingerprinting
        static_prefix = (resolved_prompt_cache.get("static_prefix") or "").strip() if resolved_prompt_cache else None

        prefix_breakpoints = compute_prefix_breakpoints(
            agent_doc, agent, resolved_model_name, resolved_provider, history,
            tools=tools_schema,
            static_prefix=static_prefix if static_prefix else None,
            latest_user=prompt
        )
        tools_breakdown = compute_tools_breakdown(
            _normalize_model_name(resolved_model_name, resolved_provider),
            getattr(agent, "tools", None),
            manager.tool_sources,
        )

        context["conversation_history"] = history

        # Stream from provider
        full_response = ""
        cancelled_by_user = False
        try:
            stream = RunProvider.run_stream(agent, enhanced_prompt, resolved_provider, resolved_model_name, context)

            from huf.ai.run_control import CANCELLED, iter_with_cancel_poll

            # Polls the cancel marker before the first provider call, between chunks and (in 2s slices)
            # while the provider is silent; a stalled/thinking call is interrupted.
            poll = iter_with_cancel_poll(stream, run_doc.name)
            async for chunk in poll:
                if chunk is CANCELLED:
                    cancelled_by_user = True
                    # Returning from the consumer does not run the poller's finally: close it so the pending
                    # provider read is cancelled and the provider stream is aclose()d now, not by GC.
                    try:
                        await poll.aclose()
                    except Exception:
                        pass
                    yield {
                        "type": "error",
                        "error": "Run cancelled",
                        "cancelled": True,
                        "success": False,
                        "agent_run_id": run_doc.name,
                        "conversation_id": conversation.name
                    }
                    return
                # Check deadline per chunk (ST-09.3)
                try:
                    budget = get_current_budget()
                    budget.check_deadline()
                except RunBudgetExceeded as budget_error:
                    try:
                        await poll.aclose()
                    except Exception:
                        pass
                    switched_off = isinstance(budget_error, AIDisabled)
                    if switched_off:
                        # Otherwise the disconnect cleanup would record a partial reply as Success.
                        _guarded_finish_started_run(
                            run_doc.name, "Failed", error_message=AI_DISABLED, end_time=now_datetime()
                        )
                        safe_commit()
                    yield {
                        "type": "error",
                        "error": AI_DISABLED if switched_off else "Run budget deadline exceeded",
                        "success": False,
                        "agent_run_id": run_doc.name,
                        "conversation_id": conversation.name
                    }
                    return

                chunk_type = chunk.get("type")

                if chunk_type == "delta":
                    full_response = chunk.get("full_response", full_response)
                    yield chunk

                elif chunk_type == "reasoning":
                    yield chunk

                elif chunk_type == "tool_call":
                    # Log tool call
                    tool_call = chunk.get("tool_call", {})
                    if tool_call:
                        raw_item = SimpleNamespace(
                            name=tool_call.get("function", {}).get("name", ""),
                            arguments=tool_call.get("function", {}).get("arguments", "{}"),
                            id=tool_call.get("id")
                        )
                        tool_call_id = log_tool_call(run_doc, conversation, raw_item, is_output=False)

                        tool_name = getattr(raw_item, "name", "Unknown Tool")
                        tool_args = getattr(raw_item, "arguments", "{}")
                        call_id = tool_call.get("id")

                        msg_content = f"Requesting Tool: {tool_name}\nArguments: {tool_args}"

                        message_doc = conv_manager.add_message(
                            conversation,
                            role="agent",
                            content=msg_content,
                            provider=resolved_provider,
                            model=resolved_model,
                            agent=agent_name,
                            run_name=run_doc.name,
                            kind="Tool Call",
                            tool_call=tool_call_id,
                            tool_call_id=call_id,
                            tool_calls=[{
                                "id": call_id,
                                "type": "function",
                                "function": {"name": tool_name, "arguments": tool_args}
                            }]
                        )
                        if call_id:
                            tool_call_message_map[call_id] = message_doc.name
                        safe_commit()

                    yield chunk

                elif chunk_type == "complete":
                    full_response = chunk.get("full_response", full_response)

                    if not (full_response or "").strip() and not run_delivery.delivered(run_doc.name):
                        # Empty completion with no tool calls — the provider
                        # failed to generate content (known with reasoning
                        # models on the 'ollama/' endpoint). Never store an
                        # empty assistant message; fail the run and emit an
                        # error frame instead of a success-looking complete.
                        error_msg = _(
                            "The model returned an empty response. Check that the model is available and supports this request."
                        )
                        frappe.log_error(
                            title="Huf Provider",
                            message=f"Empty provider response for agent '{agent_name}' (model '{resolved_model_name}')",
                        )
                        frappe.db.set_value("Agent Run", run_doc.name, {
                            "status": "Failed",
                            "error_message": error_msg,
                            "end_time": now_datetime()
                        }, update_modified=True)
                        safe_commit()
                        yield {
                            "type": "error",
                            "error": error_msg,
                            "success": False,
                            "agent_run_id": run_doc.name,
                            "conversation_id": conversation.name
                        }
                        return

                    full_response = guard_output(agent_doc, full_response, agent_name=agent_name, run_doc=run_doc, conversation=conversation)
                    usage = chunk.get("usage", {})

                    # Calculate metrics
                    cost = 0.0
                    input_tokens = 0
                    output_tokens = 0
                    cached_tokens = 0
                    cache_creation_tokens = 0
                    cache_skipped_unsupported_model = False
                    cache_skipped_below_min_tokens = False
                    total_tokens = 0
                    usage_dict = None

                    if usage:

                        round_usage = extract_round_usage(usage)
                        input_tokens = round_usage["input_tokens"]
                        output_tokens = round_usage["output_tokens"]
                        cached_tokens = round_usage["cache_read_tokens"]
                        cache_creation_tokens = round_usage["cache_write_tokens"]

                        usage_dict = normalise_usage_payload(usage)
                        if usage_dict is not None:
                            cache_skipped_unsupported_model = bool(usage_dict.get("cache_skipped_unsupported_model", False))
                            cache_skipped_below_min_tokens = bool(usage_dict.get("cache_skipped_below_min_tokens", False))
                        else:
                            cache_skipped_unsupported_model = bool(getattr(usage, "cache_skipped_unsupported_model", False))
                            cache_skipped_below_min_tokens = bool(getattr(usage, "cache_skipped_below_min_tokens", False))

                        # usage is normally a plain dict here, so getattr() would always miss;
                        # read the normalised payload and fall back to the parts.
                        total_tokens = (usage_dict or {}).get("total_tokens") or (input_tokens + output_tokens)

                    if input_tokens == 0 or output_tokens == 0:
                        try:
                            pricing_model = _normalize_model_name(resolved_model_name, resolved_provider)

                            msgs_for_count = history + [{"role": "user", "content": prompt}]
                            input_tokens = token_counter(model=pricing_model, messages=msgs_for_count)
                            output_tokens = token_counter(model=pricing_model, text=full_response)
                            total_tokens = input_tokens + output_tokens
                        except (ImportError, AttributeError, TypeError, ValueError, KeyError, RuntimeError) as e:
                            frappe.logger("huf").warning(
                                f"Fallback token counting failed: {e}"
                            )

                    try:
                        from huf.ai.cost_calculator import resolve_run_cost

                        cost_info = resolve_run_cost(
                            chunk,
                            model_name=resolved_model_name,
                            litellm_model=_normalize_model_name(resolved_model_name, resolved_provider),
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            cached_tokens=cached_tokens,
                            cache_creation_tokens=cache_creation_tokens,
                        )
                    except (ImportError, AttributeError, TypeError, ValueError, KeyError, RuntimeError) as e:
                        frappe.logger("huf").warning(
                            f"Cost calculation failed for {resolved_model_name}: {e}"
                        )
                        cost_info = {"cost": None, "source": "unknown", "status": "failed", "snapshot_json": None}
                    cost = cost_info["cost"]

                    # Update Conversation Metrics
                    safe_commit()  # as on the sync path (MariaDB 1020)
                    try:
                        frappe.db.sql("""
                            UPDATE `tabAgent Conversation`
                            SET
                                total_input_tokens = total_input_tokens + %s,
                                total_output_tokens = total_output_tokens + %s,
                                total_tokens = total_tokens + %s,
                                total_cost = total_cost + %s
                            WHERE name = %s
                        """, (input_tokens, output_tokens, total_tokens, cost or 0, conversation.name))
                    except (RuntimeError, TypeError, ValueError,
                            frappe.ValidationError, frappe.PermissionError) as e:
                        frappe.logger("huf").warning(
                            f"Failed to update conv metrics stream: {str(e)}"
                        )

                    # Save final response
                    final_message = conv_manager.add_message(
                        conversation, "agent", full_response, resolved_provider, resolved_model, agent_name, run_doc.name
                    )

                    r_res_stream = context.get("reasoning_resolution") if context else None
                    r_snap_stream = json.dumps(r_res_stream.to_dict()) if r_res_stream else None

                    # usage_dict carries the richer provider-usage shape (see
                    # providers/litellm.py _finalize_usage_totals); fields absent
                    # from it (no usage on this chunk, an older provider shape,
                    # or a payload that failed to normalise) are written as
                    # None, never coerced to 0 — a 0 would silently distort
                    # every downstream average.
                    usage_payload = usage_dict or {}
                    billed_input_tokens = usage_payload.get("billed_input_tokens")
                    if billed_input_tokens is None:
                        billed_input_tokens = input_tokens
                    peak_context_tokens = usage_payload.get("peak_context_tokens")
                    round_count = usage_payload.get("round_count")
                    tool_exchange_tokens = usage_payload.get("tool_exchange_tokens")
                    round_prompt_tokens = usage_payload.get("round_prompt_tokens") or []
                    # round_prompt_tokens[0] is the round-1, pre-call prompt size —
                    # the same measurement point as segment_tokens. Comparing
                    # against the run's summed billed_input_tokens instead would
                    # flag a divergence on every multi-round run and make the
                    # warning useless.
                    round1_prompt_tokens = round_prompt_tokens[0] if round_prompt_tokens else None
                    composition_reconciliation = reconcile_composition(
                        segment_tokens, tool_exchange_tokens, round1_prompt_tokens
                    )

                    # Snapshotted at write time so later AI Model edits cannot
                    # rewrite history for this run.
                    provider_brand = (
                        frappe.get_cached_value("AI Provider", resolved_provider, "provider_brand")
                        if resolved_provider
                        else None
                    )
                    model_context_window = resolve_model_context_window(
                        resolved_model, resolved_provider, provider_brand
                    )
                    # Same NOT NULL DEFAULT 0 coalescing as the sync write path
                    # above — see that site's comment for the full rationale.
                    if peak_context_tokens is None:
                        peak_context_tokens = 0
                    if round_count is None:
                        round_count = 0
                    if model_context_window is None:
                        model_context_window = 0

                    stream_run_update = {
                        "status": "Success",
                        "response": full_response,
                        "prompt": prompt,
                        "model": resolved_model,
                        "provider": resolved_provider,
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "cached_tokens": cached_tokens,
                        "cache_creation_tokens": cache_creation_tokens,
                        "cost": cost or 0,
                        "billed_input_tokens": billed_input_tokens,
                        "peak_context_tokens": peak_context_tokens,
                        "total_tokens": total_tokens,
                        "cache_skipped_unsupported_model": 1 if cache_skipped_unsupported_model else 0,
                        "round_count": round_count,
                        "model_context_window": model_context_window,
                        "provider_path": "litellm",
                        "execution_mode": "stream",
                        "usage_snapshot": json.dumps({
                            "schema_version": 2,
                            "input_tokens": input_tokens,
                            "output_tokens": output_tokens,
                            "cache_read_tokens": cached_tokens,
                            "cache_creation_tokens": cache_creation_tokens,
                            "cache_skipped_unsupported_model": cache_skipped_unsupported_model,
                            "cache_skipped_below_min_tokens": cache_skipped_below_min_tokens,
                            "total_tokens": total_tokens,
                            "completeness": "provider_reported" if usage else "estimated",
                            "segment_tokens": segment_tokens,
                            "tools_breakdown": tools_breakdown,
                            "prefix_breakpoints": prefix_breakpoints,
                            "billed_input_tokens": billed_input_tokens,
                            "peak_context_tokens": peak_context_tokens,
                            "round_count": round_count,
                            "tool_exchange_tokens": tool_exchange_tokens,
                            "round_prompt_tokens": round_prompt_tokens,
                            "composition_reconciliation": composition_reconciliation,
                        }),
                        "cost_source": resolve_cost_source(resolved_model, cost),
                        "cost_calculation_status": cost_info["status"],
                        "pricing_snapshot": cost_info["snapshot_json"],
                        "end_time": now_datetime()
                    }
                    if r_snap_stream:
                        stream_run_update["reasoning_snapshot"] = r_snap_stream

                    _finalized_here = _guarded_finish_started_run(
                        run_doc.name, "Success", **{k: v for k, v in stream_run_update.items() if k != "status"}
                    )
                    safe_commit()
                    mark_run_citations(run_doc.name, full_response)
                    if not _finalized_here:
                        # A sweep/cancel already finalized this run: no success `done`, no post-run side effects.
                        yield {
                            "type": "error",
                            "error": "Run was already finalized before it completed",
                            "success": False,
                            "agent_run_id": run_doc.name,
                            "conversation_id": conversation.name,
                        }
                        return

                    from huf.ai.memory.extraction import enqueue_memory_extraction

                    enqueue_memory_extraction(agent_doc, run_doc, after_commit=False)  # run committed above

                    # Handle Sub-Agent Success Lifecycle Hook
                    if parent_conversation_id and invoked_by_agent:
                        # Silent Auto-Awaken Trigger
                        try:
                            silent_trigger = f"[SILENT_TRIGGER] The sub-agent '{agent_name}' has responded. IMPORTANT: DO NOT assume this means the task was successful. Read the result carefully and appropriately relay it to the user.\nResult:\n{full_response}"
                            enqueue_job(
                                "agent_run_background",
                                "huf.ai.agent.integration.run_agent_sync",
                                timeout=300,
                                is_async=True,
                                agent_name=invoked_by_agent,
                                prompt=silent_trigger,
                                parent_conversation_id=None,
                                # The awaken is downstream of this run: it carries the run so Max Depth bounds a loop.
                                parent_run_id=run_doc.name,
                                conversation_id=parent_conversation_id,
                                channel_id=channel_id,
                                external_id=external_id
                            )
                        except (ValueError, KeyError, TypeError, AttributeError,
                                frappe.DoesNotExistError, frappe.ValidationError,
                                frappe.PermissionError, frappe.TimestampMismatchError) as hook_err:
                            frappe.logger("huf").warning(f"Agent hook dispatch failure: {hook_err!s}")

                        except Exception as hook_err:  # boundary exception handler: agent hook dispatcher
                            frappe.log_error(
                                f"Error in Sub-Agent Success Hook: {str(hook_err)}\n{frappe.get_traceback()}",
                                "Agent Integration Error"
                            )

                        frappe.publish_realtime(
                            event=f"conversation:{parent_conversation_id}",
                            message={
                                "type": "sub_agent_completed",
                                "agent_name": agent_name,
                                "status": "Success",
                                "result": full_response
                            },
                            user=frappe.session.user
                        )

                    # Auto-naming check for stream
                    try:
                        if agent_doc.autonaming_of_conversation_title:
                            conv_title = frappe.db.get_value("Agent Conversation", conversation.name, "title")
                            if conv_title and (conv_title.startswith("Chat with") or conv_title.startswith("Conversation with") or conv_title.startswith("Streaming chat with")):
                                enqueue_job(
                                    "housekeeping",
                                    "huf.ai.agent.integration.generate_conversation_title",
                                    conversation_name=conversation.name,
                                    agent_name=agent_name
                                )
                    except (RuntimeError, TypeError, ValueError, AttributeError,
                            frappe.ValidationError, frappe.PermissionError):
                        # Best-effort auto-naming enqueue; ignore failures.
                        pass

                    if context_strategy == "Summarize":
                        if len(history) >= history_limit:
                            enqueue_job(
                                "housekeeping",
                                "huf.ai.agent.integration.run_background_summarization",
                                conversation_name=conversation.name,
                                agent_name=agent_name
                            )

                    # Force commit to ensure messages, Agent Run, and background jobs are persisted to MariaDB
                    # This is necessary because streaming generators bypass the standard Frappe auto-commit lifecycle.
                    safe_commit()

                    # Normalize complete event to match REST run_agent_sync response shape
                    chunk["conversation_id"] = conversation.name
                    chunk["response"] = full_response
                    chunk["success"] = True
                    chunk["tool_calls_made"] = len(tool_call_message_map)
                    chunk["delivered_reply"] = run_delivery.delivered(run_doc.name)
                    chunk["agent_run_id"] = run_doc.name
                    chunk["agent_message_id"] = final_message.name
                    chunk["session_id"] = conv_manager.session_id
                    chunk["provider"] = resolved_provider
                    yield chunk
                    return

                elif chunk_type == "error":
                    error_msg = chunk.get("error", "Unknown error")
                    _raw_chunk_error = error_msg

                    if "ContextWindowExceededError" in error_msg:
                        try:
                            frappe.db.set_value("Agent Conversation", conversation.name, "is_active", 0)
                            transaction_checkpoint(reason="agent_streaming_progress")

                            user_error_msg = _("This conversation has exceeded the maximum token limit. Please start a new conversation to continue.")

                            conv_manager.add_message(
                                conversation=conversation,
                                role="agent",
                                content=user_error_msg,
                                provider=resolved_provider,
                                model=resolved_model,
                                agent=agent_name,
                                run_name=run_doc.name,
                                kind="Error"
                            )
                            transaction_checkpoint(reason="agent_streaming_progress")
                            chunk["error"] = user_error_msg # override so the client sees the same message
                            error_msg = user_error_msg
                        except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
                                frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as inner_e:
                            frappe.logger("huf").warning(
                                f"Failed to handle context window error in stream inner block: {str(inner_e)}"
                            )

                    elif "RateLimitError" in error_msg:
                        try:
                            user_error_msg = _("You have reached the API rate limit (requests/tokens per minute). Please wait a moment and try again.")

                            conv_manager.add_message(
                                conversation=conversation,
                                role="agent",
                                content=user_error_msg,
                                provider=resolved_provider,
                                model=resolved_model,
                                agent=agent_name,
                                run_name=run_doc.name,
                                kind="Error"
                            )
                            transaction_checkpoint(reason="agent_streaming_progress")
                            chunk["error"] = user_error_msg # override so the client sees the same message
                            error_msg = user_error_msg
                        except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
                                frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as inner_e:
                            frappe.logger("huf").warning(
                                f"Failed to handle rate limit in stream inner block: {str(inner_e)}"
                            )

                    spend_fields = {}
                    if chunk.get("error_kind") == "max_turns":
                        error_msg = chunk["error"] = _max_turns_error_text()
                        spend_fields = _spend_fields_for_failed_run(chunk.get("usage"), chunk.get("cost"))
                    chunk.pop("usage", None)
                    chunk.pop("cost", None)
                    _guarded_finish_started_run(
                        run_doc.name, "Failed", error_message=error_msg, end_time=now_datetime(), **spend_fields
                    )
                    safe_commit()

                    # Handle Sub-Agent Failure Lifecycle Hook
                    if parent_conversation_id and invoked_by_agent:
                        # Silent Auto-Awaken Trigger
                        try:
                            silent_trigger = f"[SILENT_TRIGGER] The sub-agent '{agent_name}' encountered an error during its background task.\nError:\n{error_msg}"
                            enqueue_job(
                                "agent_run_background",
                                "huf.ai.agent.integration.run_agent_sync",
                                timeout=300,
                                is_async=True,
                                agent_name=invoked_by_agent,
                                prompt=silent_trigger,
                                parent_conversation_id=None,
                                # The awaken is downstream of this run: it carries the run so Max Depth bounds a loop.
                                parent_run_id=run_doc.name,
                                conversation_id=parent_conversation_id,
                                channel_id=channel_id,
                                external_id=external_id
                            )
                        except (ValueError, KeyError, TypeError, AttributeError,
                                frappe.DoesNotExistError, frappe.ValidationError,
                                frappe.PermissionError, frappe.TimestampMismatchError) as hook_err:
                            frappe.logger("huf").warning(f"Agent hook dispatch failure: {hook_err!s}")

                        except Exception as hook_err:  # boundary exception handler: agent hook dispatcher
                            frappe.log_error(
                                f"Error in Sub-Agent Failure Hook: {str(hook_err)}\n{frappe.get_traceback()}",
                                "Agent Integration Error"
                            )

                        frappe.publish_realtime(
                            event=f"conversation:{parent_conversation_id}",
                            message={
                                "type": "sub_agent_failed",
                                "agent_name": agent_name,
                                "status": "Failed",
                                "result": error_msg
                            },
                            user=frappe.session.user
                        )

                    _sanitize_error_chunk(chunk, _raw_chunk_error)
                    chunk["success"] = False
                    chunk["agent_run_id"] = run_doc.name
                    chunk["conversation_id"] = conversation.name
                    yield chunk
                    return

        except Exception as e:
            error_msg = str(e)
            _raw_exc_msg = error_msg
            if isinstance(e, ProviderUnavailableError):
                # Expected operational failure (connection refused, model not
                # pulled, bad model prefix) — message is self-explanatory, no
                # traceback needed. The run is still marked Failed below.
                log_error_msg = getattr(e, "log_message", error_msg)
                frappe.log_error(
                    title="Huf Provider",
                    message=f"Provider unavailable for agent '{agent_name}': {log_error_msg}",
                )
            else:
                frappe.log_error(f"Agent Stream Error: {frappe.get_traceback()}", "Huf Streaming")
            if "ContextWindowExceededError" in error_msg:
                try:
                    frappe.db.set_value("Agent Conversation", conversation.name, "is_active", 0)
                    transaction_checkpoint(reason="agent_streaming_progress")

                    error_msg = _("This conversation has exceeded the maximum token limit. Please start a new conversation to continue.")

                    conv_manager.add_message(
                        conversation=conversation,
                        role="agent",
                        content=error_msg,
                        provider=resolved_provider,
                        model=resolved_model,
                        agent=agent_name,
                        run_name=run_doc.name,
                        kind="Error"
                    )
                    transaction_checkpoint(reason="agent_streaming_progress")
                except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
                        frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as inner_e:
                    frappe.logger("huf").warning(
                        f"Failed to handle context window error in stream inner block: {str(inner_e)}"
                    )

            elif "RateLimitError" in error_msg:
                try:
                    error_msg = _("You have reached the API rate limit (requests/tokens per minute). Please wait a moment and try again.")

                    conv_manager.add_message(
                        conversation=conversation,
                        role="agent",
                        content=error_msg,
                        provider=resolved_provider,
                        model=resolved_model,
                        agent=agent_name,
                        run_name=run_doc.name,
                        kind="Error"
                    )
                    transaction_checkpoint(reason="agent_streaming_progress")
                except (RuntimeError, TypeError, ValueError, KeyError, AttributeError,
                        frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError) as inner_e:
                    frappe.logger("huf").warning(
                        f"Failed to handle rate limit in stream inner block: {str(inner_e)}"
                    )

            _guarded_finish_started_run(
                run_doc.name, "Failed", error_message=error_msg, end_time=now_datetime()
            )
            safe_commit()

            # Handle Sub-Agent Failure Lifecycle Hook
            if parent_conversation_id and invoked_by_agent:
                # Silent Auto-Awaken Trigger
                try:
                    silent_trigger = f"[SILENT_TRIGGER] The sub-agent '{agent_name}' encountered an error during its background task.\nError:\n{error_msg}"
                    enqueue_job(
                        "agent_run_background",
                        "huf.ai.agent.integration.run_agent_sync",
                        timeout=300,
                        is_async=True,
                        agent_name=invoked_by_agent,
                        prompt=silent_trigger,
                        parent_conversation_id=None,
                        # The awaken is downstream of this run: it carries the run so Max Depth bounds a loop.
                        parent_run_id=run_doc.name,
                        conversation_id=parent_conversation_id,
                        channel_id=channel_id,
                        external_id=external_id
                    )
                except (ValueError, KeyError, TypeError, AttributeError,
                        frappe.DoesNotExistError, frappe.ValidationError,
                        frappe.PermissionError, frappe.TimestampMismatchError) as hook_err:
                    frappe.logger("huf").warning(f"Agent hook dispatch failure: {hook_err!s}")

                except Exception as hook_err:  # boundary exception handler: agent hook dispatcher
                    frappe.log_error(
                        f"Error in Sub-Agent Failure Hook: {str(hook_err)}\n{frappe.get_traceback()}",
                        "Agent Integration Error"
                    )

                frappe.publish_realtime(
                    event=f"conversation:{parent_conversation_id}",
                    message={
                        "type": "sub_agent_failed",
                        "agent_name": agent_name,
                        "status": "Failed",
                        "result": error_msg
                    },
                    user=frappe.session.user
                )

            yield {
                "type": "error",
                "error": error_msg if error_msg != _raw_exc_msg else _client_safe_error(e),
                "success": False,
                "agent_run_id": run_doc.name,
                "conversation_id": conversation.name
            }

    except Exception as e:
        frappe.log_error(f"Agent Stream Setup Error: {frappe.get_traceback()}", "Huf Streaming")
        yield {
            "type": "error",
            "error": _client_safe_error(e)
        }
    except (GeneratorExit, asyncio.CancelledError):
        # The consumer went away (SSE client disconnected / generator closed / task cancelled).
        client_disconnected = True
        raise
    finally:
        frappe.flags.huf_current_agent_run_id = None
        if 'run_doc' in locals() and run_doc:
            try:
                current_status = frappe.db.get_value("Agent Run", run_doc.name, "status")
                if current_status == "Started":
                    response_text = locals().get("full_response", "")
                    from huf.ai.run_control import is_run_cancelled as _is_cancelled
                    # Stop closes the stream right after the cancel request: honour the marker even when the
                    # disconnect won the race against the in-loop poll.
                    if locals().get("cancelled_by_user") or _is_cancelled(run_doc.name):
                        # User pressed Stop: keep the partial reply visible, mark the run cancelled.
                        if response_text and str(response_text).strip() and 'conv_manager' in locals() and 'conversation' in locals():
                            _save_partial_reply(
                                conv_manager,
                                conversation,
                                response_text,
                                locals().get("resolved_provider"),
                                locals().get("resolved_model"),
                                agent_name,
                                run_doc.name,
                            )
                        from huf.ai.run_control import CANCELLED_BY_USER, mark_cancelled_tool_calls
                        _guarded_fail_started_run(run_doc.name, CANCELLED_BY_USER)
                        mark_cancelled_tool_calls(run_doc.name, locals().get("context") or {
                            "conversation_id": getattr(locals().get("conversation"), "name", None),
                            "agent_run_id": run_doc.name,
                        })
                    elif locals().get("client_disconnected"):
                        # SSE client went away mid-run: keep the partial reply, fail the run, close tool rows.
                        if response_text and str(response_text).strip() and 'conv_manager' in locals() and 'conversation' in locals():
                            _save_partial_reply(
                                conv_manager,
                                conversation,
                                response_text,
                                locals().get("resolved_provider"),
                                locals().get("resolved_model"),
                                agent_name,
                                run_doc.name,
                            )
                        from huf.ai.run_control import CLIENT_DISCONNECTED, mark_cancelled_tool_calls
                        _guarded_fail_started_run(run_doc.name, CLIENT_DISCONNECTED)
                        mark_cancelled_tool_calls(run_doc.name, locals().get("context") or {
                            "conversation_id": getattr(locals().get("conversation"), "name", None),
                            "agent_run_id": run_doc.name,
                        }, message=CLIENT_DISCONNECTED)
                    elif response_text and str(response_text).strip():
                        # Save generated text so user sees the response upon reload (ChatGPT pattern)
                        if 'conv_manager' in locals() and 'conversation' in locals():
                            conv_manager.add_message(
                                conversation,
                                "agent",
                                response_text,
                                locals().get("resolved_provider"),
                                locals().get("resolved_model"),
                                agent_name,
                                run_doc.name
                            )
                        _guarded_finish_started_run(
                            run_doc.name, "Success", response=response_text, end_time=now_datetime()
                        )
                    else:
                        _guarded_finish_started_run(
                            run_doc.name, "Failed",
                            error_message="Stream disconnected before response was generated",
                            end_time=now_datetime(),
                        )
                    safe_commit()
            except Exception as clean_err:
                # Defensive finally cleanup: must not suppress the original exception.
                frappe.logger("huf").warning(
                    f"Error in stream disconnect response recovery: {clean_err}\n{frappe.get_traceback()}"
                )

# Re-exported: hooks.py and tests import these from this module.
from huf.ai.agent.permission_conditions import (  # noqa: E402
	get_context_artifact_permission_conditions,
	get_conversation_permission_conditions,
	get_message_permission_conditions,
	get_prompt_snapshot_permission_conditions,
	get_run_permission_conditions,
	get_tool_call_permission_conditions,
)
