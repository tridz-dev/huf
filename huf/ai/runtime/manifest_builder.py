"""Frappe adapter: ``Agent Run`` -> execution manifest v1 (T01-PR6).

Library only: nothing in the runtime calls this until T01-PR8/PR9, so there is
no behaviour change. ``build_manifest_from_docs`` is pure (duck-typed docs) and
``build_manifest`` loads the documents through Frappe.
"""

from __future__ import annotations

import json
from typing import Any

from huf.ai.runtime.core.manifest import (
	MANIFEST_VERSION,
	AgentSpec,
	Budget,
	ContextSpec,
	CredentialRef,
	ExecutionManifest,
	ModelSpec,
	Policies,
	ToolSpec,
	TraceSpec,
	assert_no_secrets,
	derive_key,
	sanitize_tool_name,
	sanitize_tool_schema,
	sha256_hex,
	validate,
)

_READ_TYPES = {
	"Get Document",
	"Get Multiple Documents",
	"Get List",
	"Get Amended Document",
	"Get Report Result",
	"Get Value",
	"Get Conversation Data",
	"Load Conversation Data",
	"Search Memory Records",
	"Get Memory Record",
	"GET",
}
_EXTERNAL_TYPES = {
	"POST",
	"Send Email",
	"Perplexity Search",
	"Run Agent",
	"Client Side Tool",
	"Code Execution",
}
_WRITE_TYPES = {
	"Create Document",
	"Create Multiple Documents",
	"Update Document",
	"Update Multiple Documents",
	"Delete Document",
	"Delete Multiple Documents",
	"Submit Document",
	"Cancel Document",
	"Attach File to Document",
	"Set Value",
	"Set Conversation Data",
	"Save Memory Record",
	"Archive Memory Record",
	"Promote Memory to Knowledge",
}


# Execution Profile.approval_mode options -> manifest approval modes.
_PROFILE_APPROVAL = {
	"auto approve": "none",
	"ask every time": "ask",
	"never allow": "always",  # most restrictive mode the manifest can express
	"none": "none",
	"ask": "ask",
	"always": "always",
}


def _get(doc: Any, key: str, default: Any = None) -> Any:
	if doc is None:
		return default
	if isinstance(doc, dict):
		value = doc.get(key, default)
	else:
		value = getattr(doc, key, default)
	return default if value is None else value


def _json(value: Any) -> Any:
	if isinstance(value, str) and value.strip():
		try:
			return json.loads(value)
		except ValueError:
			return None
	return value


def effect_class_for(tool_doc: Any) -> str:
	tool_type = _get(tool_doc, "types", "") or ""
	if tool_type in _READ_TYPES or _get(tool_doc, "is_read_only"):
		return "read"
	if tool_type in _WRITE_TYPES:
		return "write"
	if tool_type in _EXTERNAL_TYPES or _get(tool_doc, "is_outbound"):
		return "external"
	return "unknown"


def tool_spec_from_doc(tool_doc: Any, tier: str = "") -> ToolSpec:
	params = _json(_get(tool_doc, "params")) or _json(_get(tool_doc, "function_definition")) or {}
	if isinstance(params, dict) and "parameters" in params and "type" not in params:
		params = params["parameters"]
	return ToolSpec(
		name=sanitize_tool_name(_get(tool_doc, "tool_name") or _get(tool_doc, "name", "")),
		description=str(_get(tool_doc, "description", "")),
		json_schema=sanitize_tool_schema(params),
		effect_class=effect_class_for(tool_doc),
		requires_approval=bool(_get(tool_doc, "requires_confirmation")),
		tier=tier,
	)


def _limits(agent: Any) -> dict:
	keys = ("context_strategy", "history_limit", "summary_ratio", "max_knowledge_tokens", "max_context_chars")
	return {k: _get(agent, k) for k in keys if _get(agent, k) not in (None, "")}


def build_manifest_from_docs(
	run: Any,
	agent: Any,
	tool_docs: list | None = None,
	*,
	profile: Any = None,
	attempt: int | None = None,
	api_base: str = "",
) -> dict:
	"""Build and validate a manifest dict from already-loaded documents."""
	instructions = _get(agent, "instructions", "") or ""
	tier = _get(profile, "isolation_tier", "") or ""
	tools = [tool_spec_from_doc(t, tier=tier) for t in (tool_docs or [])]
	provider = _get(run, "provider") or _get(agent, "provider", "")
	model = _get(run, "model") or _get(agent, "model", "")
	params = {
		k: _get(agent, k)
		for k in ("temperature", "top_p", "reasoning_mode", "reasoning_effort", "reasoning_budget_tokens")
		if _get(agent, k) not in (None, "")
	}
	approval_mode = _PROFILE_APPROVAL.get((_get(profile, "approval_mode", "") or "").strip().lower(), "")
	if not approval_mode:
		approval_mode = "ask" if any(t.requires_approval for t in tools) else "none"
	knowledge = [
		_get(k, "knowledge_source")
		for k in _get(agent, "agent_knowledge", []) or []
		if _get(k, "knowledge_source")
	]
	memory_refs = [f"memory_policy:{_get(agent, 'memory_policy')}"] if _get(agent, "enable_memory") else []
	local_only = {}
	prompt_cache = {
		k: _get(agent, k)
		for k in (
			"prompt_cache_mode",
			"enable_prompt_caching",
			"cache_control_type",
			"cache_system_message",
			"cache_conversation_history",
		)
		if _get(agent, k) not in (None, "")
	}
	if prompt_cache:
		local_only["prompt_cache"] = prompt_cache
	if _get(agent, "desktop_access_cli") not in (None, "", "off"):
		local_only["desktop_pin"] = {"desktop_access_cli": _get(agent, "desktop_access_cli")}

	conversation = _get(run, "conversation", "")
	manifest = ExecutionManifest(
		manifest_version=MANIFEST_VERSION,
		run_id=str(_get(run, "name")),
		attempt=int(attempt or _get(run, "attempt", 1) or 1),
		agent=AgentSpec(
			name=str(_get(agent, "name")),
			instructions_hash=sha256_hex(instructions),
			instructions_ref=f"Agent/{_get(agent, 'name')}#instructions",
			config={
				"max_turns": _get(agent, "max_turns"),
				"run_kind": _get(run, "run_kind", "agent"),
				"is_child": bool(_get(run, "is_child")),
				"parent_run": _get(run, "parent_run", ""),
			},
		),
		model=ModelSpec(provider=str(provider), model=str(model), params=params),
		credential_ref=CredentialRef(kind="huf_secret", id=f"AI Provider/{provider}")
		if provider
		else CredentialRef(kind="none"),
		tools=tools,
		policies=Policies(
			approval_mode=approval_mode,
			network_policy_id=str(_get(profile, "network_policy", "") or ""),
		),
		context=ContextSpec(
			limits=_limits(agent),
			history_ref=f"Agent Conversation/{conversation}" if conversation else "",
			memory_refs=memory_refs,
			knowledge_refs=knowledge,
		),
		budget=Budget(
			deadline_at=str(_get(run, "budget_deadline_at")) if _get(run, "budget_deadline_at") else None
		),
		trace=TraceSpec(
			trace_id=str(_get(run, "trace_id", "") or ""), parent_span=str(_get(run, "parent_run", ""))
		),
		local_only=local_only,
	)
	manifest.callback.api_base = api_base
	manifest.callback.run_token_ref = f"Agent Run/{_get(run, 'name')}"
	data = manifest.to_dict()
	validate(data)
	assert_no_secrets(data)
	return data


def build_manifest(run_name: str, attempt: int | None = None) -> dict:
	"""Load an ``Agent Run`` and its agent/tools via Frappe and build its manifest."""
	import frappe

	run = frappe.get_doc("Agent Run", run_name)
	agent = frappe.get_doc("Agent", run.agent)
	tool_docs = [
		frappe.get_doc("Agent Tool Function", row.tool) for row in agent.get("agent_tool") or [] if row.tool
	]
	profile = (
		frappe.get_doc("Execution Profile", agent.execution_profile)
		if agent.get("execution_profile")
		else None
	)
	return build_manifest_from_docs(
		run, agent, tool_docs, profile=profile, attempt=attempt, api_base=frappe.utils.get_url()
	)


def signing_keys() -> dict[int, bytes]:
	"""Current (and overlap) manifest keys derived from the site ``encryption_key`` (ADR 0002 (a))."""
	import frappe

	secret = frappe.local.conf.get("encryption_key")
	generation = int(frappe.local.conf.get("huf_manifest_key_generation") or 1)
	keys = {generation: derive_key(secret, generation)}
	if generation > 1:
		keys[generation - 1] = derive_key(secret, generation - 1)
	return keys


__all__ = ["build_manifest", "build_manifest_from_docs", "derive_key", "effect_class_for", "signing_keys"]
