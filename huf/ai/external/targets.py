# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Run a published capability's target as the calling user (T07-PR11).

Each executor reuses the existing runner for its target and never skips a permission check:
documents are inserted with normal permissions, and the whitelisted entry points used here
enforce their own checks for ``frappe.session.user`` (the authenticated MCP caller).
"""

from __future__ import annotations

import json

import frappe

from huf.ai.external.capabilities import CapabilityError
from huf.ai.external.limits import release_agent_run, reserve_agent_run, track_agent_run
from huf.ai.external.shaping import safe_error

# Credential scope a key (or reduced OAuth token) needs to invoke each target type.
RUN_SCOPES = {
	"Procedure": "procedures:run",
	"Flow": "flows:run",
	"Agent": "agents:run",
	"Knowledge": "knowledge:read",
}


def _run_procedure(doc, args: dict, context) -> dict:
	from huf.ai.graph.procedure_runtime import run_agent_procedure_run

	status = frappe.db.get_value("Agent Procedure", doc.target_name, "status")
	if status != "Active":
		raise CapabilityError("target_unavailable", "The published procedure is not active.")
	if getattr(frappe.flags, "currently_saving", None) is None:
		frappe.flags.currently_saving = []
	run = frappe.get_doc(
		{"doctype": "Agent Procedure Run", "procedure": doc.target_name, "input_payload": json.dumps(args)}
	).insert()
	outcome = run_agent_procedure_run(run.name)
	return {
		"run_id": run.name,
		"status": getattr(outcome, "status", None),
		"output": getattr(outcome, "output", None),
		# Raw exception text stays in the server log and on the run; the client gets a code.
		"error": safe_error("procedure", getattr(outcome, "error", None), run.name),
	}


def _run_flow(doc, args: dict, context) -> dict:
	from huf.ai.flow.api import run_flow

	result = run_flow(doc.target_name, payload=args, mode="real")
	return {"run_id": result.get("flow_run_id"), "status": result.get("status")}


def _run_agent(doc, args: dict, context) -> dict:
	from huf.ai.agent.access import assert_agent_access
	from huf.ai.chat_api import run_agent_sync_chat
	from huf.api.v1.endpoints.conversations import _get_owned_conversation
	from huf.api.v1.errors import NotFoundError
	from huf.api.v1.scopes import require_agent_allowed

	require_agent_allowed(context, doc.target_name)
	assert_agent_access(frappe.get_doc("Agent", doc.target_name), user=context.user)
	conversation_id = args.get("conversation_id") or None
	if conversation_id:
		try:
			_get_owned_conversation(conversation_id, context.user)
		except NotFoundError:
			raise CapabilityError("invalid_arguments", "conversation_id was not found.") from None
	token = reserve_agent_run(context.user)
	try:
		result = run_agent_sync_chat(
			agent_name=doc.target_name,
			prompt=args["input"],
			conversation_id=conversation_id,
			create_new=not conversation_id,
		)
	except BaseException:
		release_agent_run(context.user, token)
		raise
	run_id = result.get("agent_run_id")
	track_agent_run(context.user, run_id, token)
	status = "queued" if result.get("queued") else ("completed" if result.get("success") else "failed")
	item = {
		"run_id": run_id,
		"conversation_id": result.get("conversation_id") or conversation_id,
		"status": status,
		"output": result.get("response") if status != "failed" else None,
	}
	if status == "failed":
		item["error"] = safe_error("agent", result.get("error") or result.get("response") or "failed", run_id)
	return item


def _run_knowledge(doc, args: dict, context) -> dict:
	from huf.ai.knowledge.retriever import knowledge_search

	results = knowledge_search(
		query=args["query"], knowledge_source=doc.target_name, top_k=int(args.get("top_k") or 5)
	)
	return {"results": results}


EXECUTORS = {
	"Procedure": _run_procedure,
	"Flow": _run_flow,
	"Agent": _run_agent,
	"Knowledge": _run_knowledge,
}


def execute(doc, args: dict, context) -> dict:
	fn = EXECUTORS.get(doc.target_type)
	if fn is None:
		raise CapabilityError("target_unavailable", "This capability type cannot be invoked.")
	return fn(doc, args, context)
