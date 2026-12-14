"""Backend support for the redesigned Agent form (Track-Item: AF-1).

- Workspace default model (stored in the Agent Settings single: ``default_provider`` /
  ``default_model``, which already exist, so no schema change).
- Draft-override test run: run an agent with unsaved editor values applied in memory only.
- Delete pre-check: linked-record counts so the UI can offer Archive instead of Delete.

Archive and hard delete reuse ``huf.huf.doctype.agent.agent.archive_agent`` (agent.edit
capability or owner) and ``delete_agent_cascade`` (System Manager only).
"""

import time

import frappe
from frappe import _

from huf.ai.agent.draft.records import (  # noqa: F401
    DRAFT_CHANNEL,
    _delete_pending_confirmations,
    _delete_rows,
    _discard_draft_records,
)
from huf.ai.agent.draft.overrides import (  # noqa: F401
    DRAFT_OVERRIDE_FIELDS,
    DRAFT_TABLES,
    MAX_OVERRIDE_INSTRUCTIONS,
    MAX_OVERRIDE_NAME_LENGTH,
    _cap_ignored,
    _clean_overrides,
    _clean_table_rows,
    _ignored_override_keys,
)

# Names containing these are not chat models (mirrors app_seeding.hub_orchestrator).
_NON_CHAT_MARKERS = ("embedding", "whisper", "dall-e", "gpt-image", "tts", "image", "alternate")
_CHAT_MODALITIES = {"", "text", "vision"}




def apply_draft_overrides(agent_doc, draft_overrides):
    """Apply whitelisted editor-draft overrides onto an in-memory Agent doc (never saved).

    ``agent_tool`` is a list of Agent Tool Function names that replaces the tool rows.
    Unknown keys are ignored so a draft can never touch permissions or run budgets.
    """
    if not draft_overrides:
        return agent_doc
    for key in ("instructions", "provider", "model", "temperature", "top_p"):
        if key in draft_overrides and draft_overrides[key] not in (None, ""):
            setattr(agent_doc, key, draft_overrides[key])
    if draft_overrides.get("instructions"):
        agent_doc.prompt_mode = "Local"
    if "agent_tool" in draft_overrides and draft_overrides["agent_tool"] is not None:
        existing = {row.tool: row for row in (agent_doc.get("agent_tool") or [])}
        agent_doc.set("agent_tool", [])
        for name in draft_overrides["agent_tool"]:
            row = existing.get(name)
            data = {"tool": name}
            if row:
                skip = {"name", "parent", "parenttype", "parentfield", "idx", "creation",
                        "modified", "modified_by", "owner", "docstatus", "doctype"}
                data = {k: v for k, v in row.as_dict().items() if k not in skip}
            agent_doc.append("agent_tool", data)
    for fieldname, (link, _dt, keys) in DRAFT_TABLES.items():
        rows = draft_overrides.get(fieldname)
        if rows is None:
            continue
        existing = {r.get(link): r for r in (agent_doc.get(fieldname) or [])}
        skip = {"name", "parent", "parenttype", "parentfield", "idx", "creation",
                "modified", "modified_by", "owner", "docstatus", "doctype"}
        agent_doc.set(fieldname, [])
        for row in rows:
            # Columns the editor does not send (min_score, rerank, ...) keep their saved values.
            kept = {k: v for k, v in existing[row[link]].as_dict().items() if k not in skip} if row[link] in existing else {}
            # In-memory rows get no doctype defaults, and the loaders read a missing "enabled" as off.
            defaults = {k: v for k, v in (("enabled", 1), ("mode", "Mandatory")) if k in keys}
            agent_doc.append(fieldname, {**defaults, **kept, link: row[link], **{k: row[k] for k in keys if k in row}})
    return agent_doc


def _assert_logged_in():
    if frappe.session.user == "Guest":
        frappe.throw(_("Login required."), frappe.PermissionError)


def _is_system_manager() -> bool:
    return "System Manager" in (frappe.get_roles(frappe.session.user) or [])


def _is_decision_only(model) -> bool:
    from huf.huf.doctype.ai_model.ai_model import is_decision_only_model

    return is_decision_only_model(model)


def _is_chat_model(row) -> bool:
    name = (row.get("model_name") or row.get("name") or "").lower()
    if any(marker in name for marker in _NON_CHAT_MARKERS):
        return False
    modalities = {m.strip().lower() for m in (row.get("modalities") or "").split(",")}
    return bool(modalities & _CHAT_MODALITIES) or modalities == {""}


WALLET_DEFAULT_MODEL = "claude-sonnet-5-5"


@frappe.whitelist()
def get_workspace_default_model() -> dict:
    """Return ``{provider, model}``: the saved default, else the first chat-capable model."""
    _assert_logged_in()
    if not frappe.has_permission("Agent", "read"):
        frappe.throw(_("Not permitted."), frappe.PermissionError)
    provider = frappe.db.get_single_value("Agent Settings", "default_provider")
    model = frappe.db.get_single_value("Agent Settings", "default_model")
    if model and _is_decision_only(model):
        model = None
    if provider and model:
        model_provider = frappe.db.get_value("AI Model", model, "provider")
        if model_provider:
            return {"provider": provider if provider == model_provider else model_provider, "model": model}
    if model:
        model_provider = frappe.db.get_value("AI Model", model, "provider")
        if model_provider:
            return {"provider": model_provider, "model": model}

    huf_default = _connected_huf_inference_default()
    if huf_default:
        return huf_default

    rows = frappe.get_all(
        "AI Model",
        fields=["name", "model_name", "provider", "modalities"],
        order_by="creation asc",
        limit=200,
    )
    for row in rows or []:
        if row.get("provider") and _is_chat_model(row) and _provider_is_configured(row["provider"]):
            return {"provider": row["provider"], "model": row["name"]}
    return {"provider": None, "model": None}


def _provider_is_configured(provider: str) -> bool:
    """True when the provider has a stored key or is a local endpoint (so a model on it can actually run)."""
    if frappe.db.get_value("AI Provider", provider, "is_local_llm"):
        return True
    try:
        return bool(frappe.get_doc("AI Provider", provider).get_password("api_key", raise_exception=False))
    except Exception:
        return False  # "Password not found": a key was never stored


def _connected_huf_inference_default() -> dict | None:
    """First enabled chat model of HUF Inference when it is connected (key stored), else None."""
    if not frappe.db.exists("AI Provider", "HUF Inference"):
        return None
    try:
        connected = bool(frappe.get_doc("AI Provider", "HUF Inference").get_password("api_key"))
    except frappe.ValidationError:
        connected = False  # "Password not found": never connected
    if not connected:
        return None
    rows = frappe.get_all(
        "AI Model",
        filters={"provider": "HUF Inference", "disabled": 0},
        fields=["name", "model_name", "provider", "modalities"],
        order_by="creation asc",
        limit=200,
    )
    chat_rows = [row for row in rows or [] if _is_chat_model(row)]
    # Prefer the wallet default; catalogue ids carry a vendor prefix ("anthropic/claude-sonnet-5-5").
    for row in chat_rows:
        if row["name"].rsplit("/", 1)[-1] == WALLET_DEFAULT_MODEL:
            return {"provider": row["provider"], "model": row["name"]}
    if chat_rows:
        return {"provider": chat_rows[0]["provider"], "model": chat_rows[0]["name"]}
    return None


@frappe.whitelist(methods=["POST"])
def set_workspace_default_model(provider: str = None, model: str = None) -> dict:
    """Save the workspace default model (System Manager only)."""
    if not _is_system_manager():
        frappe.throw(_("Only System Manager may set the workspace default model."), frappe.PermissionError)
    if not model:
        frappe.throw(_("Model is required."), frappe.ValidationError)
    model_provider = frappe.db.get_value("AI Model", model, "provider")
    if not model_provider:
        frappe.throw(_("AI Model '{0}' was not found.").format(model), frappe.ValidationError)
    if _is_decision_only(model):
        frappe.throw(_("AI Model '{0}' only supports the Decision modality and cannot be the default model.").format(model), frappe.ValidationError)
    if provider and provider != model_provider:
        frappe.throw(_("Model '{0}' does not belong to provider '{1}'.").format(model, provider), frappe.ValidationError)
    frappe.db.set_single_value(
        "Agent Settings", {"default_provider": model_provider, "default_model": model}
    )
    return {"provider": model_provider, "model": model}



DRAFT_TEST_LIMIT_PER_MIN = 10


def _check_draft_rate_limit():
    """Per-user cap: 10 draft tests per minute. Atomic: one INCR, TTL set on first hit."""
    key = frappe.cache.make_key(f"huf_draft_test_rl:{frappe.session.user}")
    count = frappe.cache.incrby(key, 1)
    if count == 1 or frappe.cache.ttl(key) in (-1, None):
        frappe.cache.expire(key, 60)
    if count > DRAFT_TEST_LIMIT_PER_MIN:
        frappe.throw(_("Too many draft tests. Please wait a minute."), frappe.ValidationError)


def _validate_draft_overrides(overrides: dict, agent_doc=None):
    """Permission-check overridden tools and validate provider/model like set_workspace_default_model."""
    for name in overrides.get("agent_tool") or []:
        if not frappe.has_permission("Agent Tool Function", "read", name):
            frappe.throw(_("Tool '{0}' was not found.").format(name), frappe.ValidationError)
    for fieldname, (link, doctype, _keys) in DRAFT_TABLES.items():
        for row in overrides.get(fieldname) or []:
            name = row[link]
            if not frappe.db.exists(doctype, name) or not frappe.has_permission(doctype, "read", name):
                if doctype == "MCP Server" and agent_doc is not None:
                    from huf.ai.remote_site.draft_checks import throw_if_bad_key

                    throw_if_bad_key(agent_doc, name)
                frappe.throw(_("{0} '{1}' was not found.").format(doctype, name), frappe.ValidationError)
    model, provider = overrides.get("model"), overrides.get("provider")
    if model:
        row = frappe.db.get_value("AI Model", model, ["provider", "model_name", "modalities"], as_dict=True)
        if not row or not row.get("provider"):
            frappe.throw(_("AI Model '{0}' was not found.").format(model), frappe.ValidationError)
        if provider and provider != row["provider"]:
            frappe.throw(
                _("Model '{0}' does not belong to provider '{1}'.").format(model, provider), frappe.ValidationError
            )
        if not provider:
            overrides["provider"] = row["provider"]
        if not _is_chat_model({"name": model, **row}):
            frappe.throw(_("Model '{0}' is not a chat model.").format(model), frappe.ValidationError)
    elif provider and not frappe.db.exists("AI Provider", provider):
        frappe.throw(_("AI Provider '{0}' was not found.").format(provider), frappe.ValidationError)


RESERVED_RUN_KINDS = ("draft_test", "eval")
RESERVED_CHANNELS = ("draft_test", "eval")


def reject_reserved_run_markers(run_kind=None, channel_id=None):
    """Refuse caller-supplied markers that mean "throwaway" or "evaluation".

    A run with run_kind draft_test/eval is left out of run stats and analytics, skips memory
    extraction, and (draft_test) is deleted by the purge job. Those labels are set only by the
    Try-it endpoint and the eval runner, never by the public run/chat APIs (run_agent_sync, run_agent_sync_chat, create_conversation).
    """
    if run_kind in RESERVED_RUN_KINDS or channel_id in RESERVED_CHANNELS:
        frappe.throw(_("run_kind and channel_id values 'draft_test' and 'eval' are reserved."), frappe.ValidationError)


DISCARD_RETRIES = 3


def _safe_discard_draft_records(run_name=None, conversation_name=None):
    """Discard with deadlock retry; never raises (the daily purge sweeps leftovers)."""
    deadlock = getattr(frappe, "QueryDeadlockError", ())
    for attempt in range(DISCARD_RETRIES):
        try:
            _discard_draft_records(run_name, conversation_name)
            return True
        except deadlock:
            # MariaDB aborted the whole transaction; start a clean one before retrying.
            try:
                frappe.db.rollback()
            except Exception:
                pass
            if attempt + 1 < DISCARD_RETRIES:
                time.sleep(0.1 * (attempt + 1))
                continue
            _log_discard_failure(run_name, conversation_name)
        except Exception:
            _log_discard_failure(run_name, conversation_name)
            break
    return False


def _log_discard_failure(run_name, conversation_name):
    try:
        frappe.log_error(
            title="Draft test discard failed",
            message=f"run={run_name} conversation={conversation_name}; left for the daily purge",
        )
    except Exception:
        pass


MISSING_KEY_MESSAGE = "This agent's model has no API key. Add a key in Providers."
HUF_INFERENCE_DISCONNECTED_MESSAGE = "HUF Inference is disconnected. Reconnect it in Providers to continue."
_MISSING_KEY_MARKERS = (
    "password not found",
    "api key",
    "api_key",
    "no api key",
    "authentication",
    "unauthorized",
    "invalid x-api-key",
    "incorrect api key",
)


def friendly_run_error(error):
    """Return (message, code) with provider/credential failures mapped to a friendly message."""
    if not error:
        return error, None
    low = str(error).lower()
    if any(m in low for m in _MISSING_KEY_MARKERS):
        if "huf inference" in low:
            return HUF_INFERENCE_DISCONNECTED_MESSAGE, "huf_inference_disconnected"
        return MISSING_KEY_MESSAGE, "missing_api_key"
    return error, None


def purge_draft_test_records():
    """Daily safety net: remove draft-test leftovers (crashed or killed runs)."""
    from frappe.utils import add_to_date

    cutoff = add_to_date(None, hours=-1)
    runs = frappe.get_all(
        "Agent Run",
        filters={"run_kind": "draft_test", "creation": ["<", cutoff]},
        fields=["name", "conversation"],
        limit_page_length=0,
    )
    for r in runs:
        # Commit per item so a later deadlock/rollback cannot undo the deletes already done.
        if _safe_discard_draft_records(r["name"], r["conversation"]):
            frappe.db.commit()
    # Orphaned draft conversations (crash before the run was inserted).
    for name in frappe.get_all(
        "Agent Conversation",
        filters={"channel": DRAFT_CHANNEL, "creation": ["<", cutoff]},
        pluck="name",
        limit_page_length=0,
    ):
        if _safe_discard_draft_records(None, name):
            frappe.db.commit()


def _draft_tool_calls(run_name) -> list:
	"""Tool calls of a draft run with the raw args the model sent and the result (rows are discarded after)."""
	if not run_name:
		return []
	try:
		return frappe.get_all(
			"Agent Tool Call",
			filters={"agent_run": run_name},
			fields=["tool", "tool_args", "tool_result", "status", "error_message"],
			order_by="creation asc",
		)
	except Exception:
		return []


def _check_draft_spend_cap(agent_doc, provider, model) -> None:
    """Refuse a Try panel run the Agent Settings spend cap would block anywhere else (nothing is written)."""
    from huf.ai.run_budget import RunBudget, RunBudgetExceeded, estimate_run_cost

    budget = RunBudget.from_agent(agent_doc)
    if not budget.spend_cap_usd:
        return
    estimate = estimate_run_cost(agent_doc, model=model, provider=provider)
    try:
        budget.check_spend(estimate)
    except RunBudgetExceeded:
        frappe.throw(
            _("Spend cap reached: the estimated cost of this test (${0}) exceeds the Agent Settings spend cap (${1}). "
              "Raise or clear the cap in Agent Settings to run it.").format(
                f"{estimate:.6f}", f"{budget.spend_cap_usd:g}"),
            RunBudgetExceeded,
        )


@frappe.whitelist(methods=["POST"])
def run_agent_draft_test(agent_name: str, prompt: str, draft_overrides=None, approved_calls=None) -> dict:
    """Run a saved agent once with unsaved draft values applied in memory (never saved).

    Requires write access to the agent (agent.edit capability). Non-streaming.

    ``approved_calls`` (``[{tool, args_hash}]``, from the ``confirmation_request`` a previous test returned)
    is the Try panel's approve-once: each matching approval-gated call runs once in this test only, held in
    memory, never stored.
    """
    if not agent_name or not prompt:
        frappe.throw(_("Agent Name and prompt are required."), frappe.ValidationError)
    try:
        agent_doc = frappe.get_doc("Agent", agent_name)
        agent_doc.check_permission("write")
    except (frappe.PermissionError, frappe.DoesNotExistError):
        # Same answer for a missing agent and one the caller cannot edit (no name oracle).
        frappe.throw(_("You need edit access to this agent to run a draft test."), frappe.PermissionError)
    _check_draft_rate_limit()  # before any per-name DB lookups
    overrides = _clean_overrides(draft_overrides)
    # Unknown keys never apply (permissions, budgets, max_tokens...). Not an error, so older
    # callers keep working, but the caller is told (capped) and it is logged.
    ignored_overrides, ignored_overrides_more = _cap_ignored(_ignored_override_keys(draft_overrides))
    if ignored_overrides:
        frappe.logger("huf").warning(
            "run_agent_draft_test ignored unknown overrides %s (+%s more) for agent %s",
            ignored_overrides, ignored_overrides_more, agent_name,
        )
    _validate_draft_overrides(overrides, agent_doc)
    from huf.ai import draft_approvals

    grants = draft_approvals.clean_grants(approved_calls)
    if not frappe.has_permission("Agent Run", "create"):
        frappe.throw(_("You do not have permission to create an Agent Run."), frappe.PermissionError)

    from huf.ai.agent.integration import (
        ConversationManager,
        _execute_agent_run,
        _resolve_effective_model,
        _next_run_sequence,
    )

    draft_doc = apply_draft_overrides(frappe.get_doc("Agent", agent_name), overrides)
    provider, model, _model_name = _resolve_effective_model(
        draft_doc, model=overrides.get("model"), provider=overrides.get("provider")
    )

    _check_draft_spend_cap(draft_doc, provider, model)

    frappe.flags.huf_tool_trace = []
    channel = "draft_test"
    conv_manager = ConversationManager(agent_name=agent_name, channel=channel, external_id=None)
    conversation = conv_manager.create_new_conversation(title=f"Draft test of {agent_name}")
    run_doc = None
    started = time.monotonic()
    try:
        conv_manager.add_message(conversation, "user", prompt, provider, model, agent_name, None)
        run_doc = frappe.get_doc({
            "doctype": "Agent Run",
            "agent": agent_name,
            "status": "Started",
            "conversation": conversation.name,
            "prompt": prompt,
            "model": model,
            "provider": provider,
            "sequence": _next_run_sequence(conversation.name),
            "run_kind": "draft_test",
        })
        run_doc.insert()
        if grants:
            draft_approvals.set_grants(run_doc.name, grants, agent_name)
        result = _execute_agent_run(
            agent_name=agent_name,
            run_id=run_doc.name,
            conversation_id=conversation.name,
            prompt=prompt,
            provider=provider,
            model=model,
            channel_id=channel,
            skip_user_message=True,
            draft_overrides=overrides,
        ) or {}
        latency_ms = int((time.monotonic() - started) * 1000)

        run = frappe.db.get_value(
            "Agent Run",
            run_doc.name,
            ["status", "response", "error_message", "input_tokens", "output_tokens", "total_tokens"],
            as_dict=True,
        ) or {}
        calls = _draft_tool_calls(run_doc.name) or list(frappe.flags.get("huf_tool_trace") or [])
    except Exception as exc:
        message, code = friendly_run_error(str(exc))
        if code:
            return {
                "success": False, "response": None, "error": message, "error_code": code,
                "agent_run_id": None, "conversation_id": None,
                # keep what the model really sent even when the run then failed (loop, timeout)
                "tool_calls": _draft_tool_calls(run_doc.name if run_doc else None)
                or list(frappe.flags.get("huf_tool_trace") or []),
                "latency_ms": int((time.monotonic() - started) * 1000),
                "tokens": {"input": None, "output": None, "total": None},
                "ignored_overrides": ignored_overrides,
                "ignored_overrides_more": ignored_overrides_more,
            }
        raise
    finally:
        draft_approvals.clear_grants()
        _safe_discard_draft_records(run_doc.name if run_doc else None, conversation.name)
        frappe.flags.huf_tool_trace = None
    error, error_code = friendly_run_error(run.get("error_message"))
    if result.get("multi_run_skipped"):
        error = _(
            "This agent runs as a multi-step orchestration. A draft test does not start it, so nothing ran. "
            "Test it from Chat instead."
        )
        error_code = "multi_run_skipped"
    response_text = run.get("response") or result.get("response")
    return {
        "success": run.get("status") == "Success" and not error_code,
        "response": response_text,
        "error": error,
        "error_code": error_code,
        "agent_run_id": None,
        "conversation_id": None,
        "tool_calls": calls,
        "latency_ms": latency_ms,
        "tokens": {
            "input": run.get("input_tokens"),
            "output": run.get("output_tokens"),
            "total": run.get("total_tokens"),
        },
        "ignored_overrides": ignored_overrides,
        "ignored_overrides_more": ignored_overrides_more,
    }


@frappe.whitelist()
def get_agent_delete_precheck(agent_name: str) -> dict:
    """Counts of records linked to an agent, plus what the UI may offer."""
    doc = frappe.get_doc("Agent", agent_name)
    doc.check_permission("read")
    counts = {
        "conversations": frappe.db.count("Agent Conversation", {"agent": agent_name}),
        "runs": frappe.db.count("Agent Run", {"agent": agent_name}),
        "automations": frappe.db.count("Automation", {"agent": agent_name}),
        "triggers": frappe.db.count("Agent Trigger", {"agent": agent_name}),
    }
    linked = any(counts.values())
    from huf.permissions import has_capability

    user = frappe.session.user
    can_archive = bool(has_capability(user, "agent.edit") or doc.owner == user)
    can_delete = _is_system_manager()
    return {
        "agent": agent_name,
        "counts": counts,
        "has_linked": linked,
        "disabled": bool(doc.disabled),
        "can_delete": can_delete,
        "can_archive": can_archive,
        "suggest_archive": linked and can_archive,
        "archive_method": "huf.huf.doctype.agent.agent.archive_agent",
        "delete_method": "huf.huf.doctype.agent.agent.delete_agent_cascade",
    }
