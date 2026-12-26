"""
Provisioning for the seeded "Hub Orchestrator" system agent.

The versioned seed lives at huf/huf/agents/hub-orchestrator.json (modeled on
demo-assistant.json). Provider/model are deliberately NOT in the seed file:
they are resolved at provision time from the first AI Provider that actually
has an api_key set, so the generic seed upsert can never overwrite a keyed
provider choice.

Entry points:
- create_hub_orchestrator_agent(): called from huf.install after_install and
  after_migrate. Idempotent.
- on_ai_provider_update(doc, method): doc_events hook for "AI Provider"
  on_update; re-provisions the orchestrator when a provider key is first saved.
"""

import json
import re
from contextlib import contextmanager
from pathlib import Path

import frappe

from huf.ai.model_catalogue import RETIRED

logger = frappe.logger("huf")

HUB_AGENT_NAME = "Hub Orchestrator"
SEED_FILE = "hub-orchestrator.json"

# Ordered chat-model preferences; the first one present in AI Model for the
# chosen provider wins. Falls back to the provider's first non-specialized model.
PREFERRED_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-flash-latest",
    "gemini-3.5-flash-lite",
    "gpt-5.4-mini",
    "claude-haiku-5-5",
    "~google/gemini-flash-latest",
    "~openai/gpt-mini-latest",
    "sonar",
    "command-a-03-2025",
]

# Retired models are never auto-selected (single source: the catalogue).
DEPRECATED_MODELS = frozenset(RETIRED)

# Model names matching these are not chat models; never auto-select them.
_NON_CHAT_MARKERS = ("embedding", "whisper", "dall-e", "gpt-image", "tts", "image", "alternate")

# Hub builder tools (huf.ai.tools.builder, synced by the tool registry on
# after_migrate) that let the hub chat create tables/agents/tools/prompts.
BUILDER_TOOL_NAMES = (
    "create_huf_table",
    "list_table_rows",
    "add_table_row",
    "update_table_row",
    "delete_table_row",
    "draft_agent",
    "update_agent_prompt",
    "attach_agent_tools",
    "publish_agent",
    "create_agent_tool",
    "list_provider_options",
    "ask_user",
    "list_agents",
    "find_existing_agents",
    "discover_site_capabilities",
    "delegate_to_agent",
    "get_agent",
    "list_apps",
    "get_app",
    "draft_app",
    "update_app",
    "install_app",
    "set_app_icon",
    "list_app_components",
    "render_app_component",
    "list_flows",
    "get_flow",
    "list_flow_node_types",
    "describe_flow_node_type",
    "list_flow_step_tools",
    "list_gateways",
    "describe_doctype_for_flow",
    "get_flow_data_catalog",
    "validate_flow_draft",
    "get_flow_run_trace",
    "diagnose_flow_run",
    "get_agent_run_trace",
    "create_flow_draft",
    "update_flow_draft",
    "fork_flow_to_draft",
    "generate_flow_test_payload",
    "dry_run_flow",
    "propose_procedure",
    "create_procedure_from_proposal",
    "draft_skill",
    "propose_eval_cases",
    "get_solution_plan",
    "test_solution",
    "deploy_solution_plan",
    "preview_flow_publish",
    "publish_flow_draft",
    "resolve_recent_resource",
    "erpnext_list_reports",
    "test_gateway_health",
    "list_pairing_requests",
    "approve_pairing_code",
    "setup_gateway",
)


def _attach_builder_tools(agent) -> bool:
    """Attach hub builder tools to the orchestrator doc, idempotently.

    Only attaches tools already synced into Agent Tool Function records
    (tool sync runs before seeding on after_migrate). Returns True if any
    tool was added.
    """
    existing = {row.tool for row in agent.get("agent_tool") or []}
    added = False
    for tool_name in BUILDER_TOOL_NAMES:
        if tool_name not in existing and frappe.db.exists("Agent Tool Function", tool_name):
            agent.append("agent_tool", {"tool": tool_name})
            added = True
    return added


def ensure_hub_orchestrator_tools() -> bool:
    """Attach builder tools to an existing Hub Orchestrator. Idempotent."""
    if not frappe.db.exists("Agent", HUB_AGENT_NAME):
        return False
    agent = frappe.get_doc("Agent", HUB_AGENT_NAME)
    if not _attach_builder_tools(agent):
        return False
    with _seeding_flag():
        agent.save(ignore_permissions=True)
    logger.info("Hub Orchestrator builder tools attached.")
    return True


@contextmanager
def _seeding_flag():
    """Set frappe.flags.in_seeding so the Agent is_system guards pass, then restore."""
    previous = getattr(frappe.flags, "in_seeding", False)
    frappe.flags.in_seeding = True
    try:
        yield
    finally:
        frappe.flags.in_seeding = previous


def _seed_path() -> Path:
    return Path(frappe.get_app_path("huf")) / "huf" / "agents" / SEED_FILE


def _load_seed_data() -> dict:
    with open(_seed_path(), encoding="utf-8") as f:
        return json.load(f)


def _provider_has_key(provider_name) -> bool:
    """True only if the provider exists and has an api_key. Never logs/returns the value."""
    if not provider_name or not frappe.db.exists("AI Provider", provider_name):
        return False
    try:
        return bool(frappe.get_doc("AI Provider", provider_name).get_password("api_key"))
    except frappe.ValidationError:
        # Frappe raises "Password not found" when no password row exists at all.
        return False


def _find_keyed_provider():
    """HUF Inference when connected, else first AI Provider (by creation) with an api_key, else None."""
    if _provider_has_key("HUF Inference"):
        return "HUF Inference"
    for name in frappe.get_all("AI Provider", pluck="name", order_by="creation asc"):
        if _provider_has_key(name):
            return name
    return None


def _default_model_for_provider(provider_name):
    """Sensible default chat model for a provider from existing AI Model records.

    Excludes Decision-only models (where modalities == "Decision" exactly) by modality,
    not just by name marker matching.
    """
    from huf.huf.doctype.ai_model.ai_model import is_decision_only_model

    models = frappe.get_all(
        "AI Model",
        filters={"provider": provider_name},
        pluck="name",
        order_by="creation asc",
    )
    if not models:
        return None

    # Filter out Decision-only models
    chat_models = [m for m in models if not is_decision_only_model(m)]

    for preferred in PREFERRED_MODELS:
        if preferred in chat_models:
            return preferred
    for model in chat_models:
        if not any(marker in model.lower() for marker in _NON_CHAT_MARKERS):
            return model
    return None


def _fallback_provider_model():
    """
    Provider/model to store when nothing has a key yet. Mirrors the
    demo-assistant convention (OpenAI + gpt-5.4-mini) so the record passes
    Link and mandatory validation while staying disabled.
    """
    if frappe.db.exists("AI Provider", "OpenAI") and frappe.db.exists("AI Model", "gpt-5.4-mini"):
        return "OpenAI", "gpt-5.4-mini"
    providers = frappe.get_all("AI Provider", pluck="name", order_by="creation asc", limit=1)
    if providers:
        model = _default_model_for_provider(providers[0])
        if model:
            return providers[0], model
    return None, None


def create_hub_orchestrator_agent() -> bool:
    """
    Idempotently seed the Hub Orchestrator system agent.

    - Skips creation if the agent already exists, but still tries to fix a
      broken provisioning (provider without a key / no model) when a keyed
      provider is available.
    - Picks the first AI Provider with an api_key plus its default model.
    - If no provider has a key yet, seeds the agent disabled=1 (with the
      demo-assistant-style placeholder provider so validation passes); it is
      enabled automatically once a provider key is saved.

    Returns True if the agent was created.
    """
    if frappe.db.exists("Agent", HUB_AGENT_NAME):
        provision_hub_orchestrator()
        ensure_hub_orchestrator_tools()
        ensure_hub_orchestrator_instructions()
        return False

    seed = _load_seed_data()
    doc = frappe.get_doc({"doctype": "Agent", **seed})

    provider_name = _find_keyed_provider()
    model = _default_model_for_provider(provider_name) if provider_name else None

    if provider_name and model:
        doc.provider = provider_name
        doc.model = model
        doc.disabled = 0
    else:
        fallback_provider, fallback_model = _fallback_provider_model()
        if fallback_provider and fallback_model:
            doc.provider = fallback_provider
            doc.model = fallback_model
        else:
            # No provider/model records at all: insert anyway so the locked
            # record exists; bypass the mandatory check like install.py does.
            doc.flags.ignore_mandatory = True
        doc.disabled = 1
        logger.info(
            "Hub Orchestrator seeded disabled: no AI Provider has an API key yet. "
            "It will be enabled automatically when a provider key is saved."
        )

    doc.source_app = "huf"
    doc.source_file = f"huf/agents/{SEED_FILE}"
    _attach_builder_tools(doc)
    with _seeding_flag():
        doc.insert(ignore_permissions=True)
    logger.info(f"Hub Orchestrator agent seeded (disabled={doc.disabled}).")
    return True


# Bumped with each instructions change so already-installed sites pick up the new instructions.
INSTRUCTIONS_MARKER = "HUB DELEGATE v1"


_PLAYBOOK_RE = re.compile(r"\[FLOW BUILDER PLAYBOOK v(\d+)\].*?\[/FLOW BUILDER PLAYBOOK v\d+\]", re.DOTALL)


def _playbook_block(text: str):
    """The marked FLOW BUILDER playbook block in ``text`` as (block, version), or (None, 0)."""
    match = _PLAYBOOK_RE.search(text or "")
    return (match.group(0), int(match.group(1))) if match else (None, 0)


def _merge_playbook(current: str, seeded: str):
    """``current`` with the seeded playbook block added or upgraded; everything else stays as the admin left it.

    Returns None when nothing changes (no block in the seed, or the site already has this version or newer).
    """
    block, version = _playbook_block(seeded)
    if not block:
        return None
    old_block, old_version = _playbook_block(current)
    if old_block:
        if old_version >= version:
            return None
        return current.replace(old_block, block, 1)
    return current.rstrip("\n") + "\n\n" + block + "\n"


def ensure_hub_orchestrator_instructions() -> bool:
    """Push the seeded instructions onto an existing Hub Orchestrator.

    The generic provisioning never re-reads the seed file, so already-installed
    sites would keep the pre-triage prompt. The agent is a locked system record.
    Instructions lacking the full-refresh marker are replaced by the seed (legacy
    behaviour). Instructions that carry it are never replaced: only the marked
    FLOW BUILDER playbook block is appended or upgraded, so admin edits survive.
    Idempotent.
    """
    if not frappe.db.exists("Agent", HUB_AGENT_NAME):
        return False
    current = frappe.db.get_value("Agent", HUB_AGENT_NAME, "instructions") or ""
    seeded = _load_seed_data().get("instructions")
    if not seeded or seeded == current:
        return False
    if INSTRUCTIONS_MARKER in current:
        merged = _merge_playbook(current, seeded)
        if merged is None:
            return False
        frappe.db.set_value("Agent", HUB_AGENT_NAME, "instructions", merged)
        logger.info("Hub Orchestrator flow builder playbook updated.")
        return True
    frappe.db.set_value("Agent", HUB_AGENT_NAME, "instructions", seeded)
    logger.info("Hub Orchestrator instructions refreshed from seed.")
    return True


def provision_hub_orchestrator(provider_doc=None) -> bool:
    """Assign a usable provider/model pair to Hub Orchestrator if unconfigured."""
    if not frappe.db.exists("Agent", HUB_AGENT_NAME):
        return False

    agent = frappe.get_doc("Agent", HUB_AGENT_NAME)
    if (
        agent.provider
        and agent.model
        and _provider_has_key(agent.provider)
        and agent.model not in DEPRECATED_MODELS
    ):
        return False

    if provider_doc is not None and provider_doc.get_password("api_key", raise_exception=False):
        provider_name = provider_doc.name
    else:
        provider_name = _find_keyed_provider()
    if not provider_name:
        return False

    model = _default_model_for_provider(provider_name)
    if not model:
        return False

    agent.provider = provider_name
    agent.model = model
    agent.disabled = 0
    with _seeding_flag():
        agent.save(ignore_permissions=True)
    logger.info(f"Hub Orchestrator provisioned with provider '{provider_name}' and model '{model}'.")
    return True


def on_ai_provider_update(doc, method=None):
    """doc_events hook: when an AI Provider is saved with an api_key, make sure
    Hub Orchestrator can use it (re-provision if it had no usable provider)."""
    try:
        if doc.get_password("api_key", raise_exception=False):
            provision_hub_orchestrator(provider_doc=doc)
    except Exception as e:
        frappe.log_error(title="Hub Orchestrator", message=f"Hub Orchestrator re-provisioning failed: {e}")
