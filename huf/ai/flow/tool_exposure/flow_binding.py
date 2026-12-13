"""Run-time exposure of bound Flows as agent tools. Permission and pin checks happen at CALL time, every call."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import frappe

TOOL_NAME_PREFIX = "flow__"
RUN_OK = "Success"
MAX_FLOW_TOOL_DEPTH = 3


@dataclass(frozen=True)
class BoundFlow:
	binding_name: str
	agent: str
	flow: str
	flow_version: int
	tool_name: str
	description: str
	input_schema: dict
	requires_approval: bool = False
	priority: int = 0


def _tool_name(flow_id: str, override: str | None) -> str:
	return TOOL_NAME_PREFIX + (override or re.sub(r"[^a-zA-Z0-9_-]", "_", flow_id))[:48]


def get_bound_flows_for_agent(agent_name: str) -> list[BoundFlow]:
	"""Enabled Flow bindings that are still exposed and eligible; the same per-agent cap as procedures applies."""
	if not agent_name:
		return []
	from huf.ai.flow.tool_exposure.binding_validation import eligibility
	from huf.ai.graph.procedure_binding import get_binding_cap

	rows = frappe.get_all(
		"Agent Procedure Binding",
		filters={"agent": agent_name, "enabled": 1, "target_type": "Flow"},
		fields=["name", "flow", "flow_version", "priority"],
		order_by="priority desc, modified desc",
	)
	out: list[BoundFlow] = []
	cap = get_binding_cap()
	for b in rows:
		if len(out) >= cap or not b.flow:
			break
		info = eligibility(b.flow)
		if not info["eligible"] or not info["state"]["row"].expose_as_tool:
			continue
		row, graph = info["state"]["row"], info["state"]["graph"]
		out.append(
			BoundFlow(
				binding_name=b.name,
				agent=agent_name,
				flow=b.flow,
				flow_version=int(b.flow_version or 0),
				tool_name=_tool_name(b.flow, row.tool_name),
				description=(row.tool_description or row.flow_name or b.flow)[:1000],
				input_schema=(graph.get("contract") or {}).get("input_schema") or {"type": "object", "properties": {}},
				requires_approval=bool(row.tool_requires_approval),
				priority=b.priority or 0,
			)
		)
	return out


def _fail(status: str, error: str, run: str | None = None) -> dict:
	return {"ok": False, "status": status, "run": run, "output": None, "error": error}


def _check_caller(flow_id: str) -> str | None:
	"""A message when the CALLER (session user) may not use this flow as a tool, else None."""
	from huf.ai.flow.app_scope.access import is_privileged
	from huf.ai.flow.app_scope.api_guards import guard_flow
	from huf.permissions import has_capability

	user = frappe.session.user
	try:
		guard_flow(flow_id, "test")
	except frappe.PermissionError:
		return "Not permitted to use this flow."
	if is_privileged(user):
		return None
	if not has_capability(user, "flows.use"):
		return "Not permitted: the flows.use capability is required."
	if not frappe.has_permission("Flow Definition", "read", doc=flow_id):
		return "Not permitted to read this flow."
	return None


def _valid_args(schema: dict, args: dict) -> str | None:
	try:
		import jsonschema

		jsonschema.validate(args, schema)
	except ImportError:
		missing = [k for k in schema.get("required") or [] if k not in args]
		return f"Missing required input: {', '.join(missing)}" if missing else None
	except jsonschema.ValidationError as exc:
		return f"Invalid input: {exc.message}"
	return None


def invoke_bound_flow(bound: BoundFlow, args: dict, *, approved: bool = False) -> dict:
	"""Run a bound flow once, as the caller. Never raises: returns ``{ok, status, run, output, error}``."""
	depth = int(getattr(frappe.flags, "huf_flow_tool_depth", 0) or 0)
	if depth >= MAX_FLOW_TOOL_DEPTH:
		return _fail("recursion_limit", f"Flow tool recursion depth limit ({MAX_FLOW_TOOL_DEPTH}) exceeded.")
	ancestry = list(getattr(frappe.flags, "huf_flow_tool_ancestry", None) or [])
	if bound.flow in ancestry:
		return _fail("recursion_limit", f"Recursive flow tool invocation detected for '{bound.flow}'.")
	frappe.flags.huf_flow_tool_depth = depth + 1
	frappe.flags.huf_flow_tool_ancestry = ancestry + [bound.flow]
	try:
		denied = _check_caller(bound.flow)
		if denied:
			return _fail("permission_denied", denied)
		from huf.ai.flow.tool_exposure.binding_validation import eligibility
		from huf.ai.flow.versions.service import graph_fingerprint

		info = eligibility(bound.flow)
		state = info["state"]
		if not state or not state["row"].expose_as_tool:
			return _fail("not_exposed", "This flow is no longer exposed as a tool.")
		if not info["eligible"]:
			return _fail("ineligible", " ".join(info["reasons"]))
		pinned = frappe.db.get_value("Flow Version", {"flow": bound.flow, "version_number": bound.flow_version}, "fingerprint")
		if not pinned or pinned != graph_fingerprint(state["graph"]):
			return _fail(
				"version_mismatch",
				f"The flow changed since version {bound.flow_version} was bound; re-publish and rebind to use the new version.",
			)
		if bound.requires_approval and not approved:
			return _fail("approval_required", "This tool needs approval before it can run.")
		bad = _valid_args(bound.input_schema, args or {})
		if bad:
			return _fail("invalid_input", bad)

		from huf.ai.flow import engine

		run = engine.create_flow_run(flow_id=bound.flow, payload=dict(args or {}), trigger_type="Manual", mode="real")
		engine.run_flow(run.name)
		run.reload()
		ok = run.status == RUN_OK
		return {
			"ok": ok,
			"status": run.status,
			"run": run.name,
			"output": _output_of(run) if ok else None,
			"error": None if ok else (run.last_error or f"The flow run ended as {run.status}."),
		}
	except Exception as exc:  # noqa: BLE001 - a failing flow never fails the agent
		frappe.logger("huf").warning(f"Bound flow {bound.flow} raised: {exc!s}")
		return _fail("error", str(exc))
	finally:
		frappe.flags.huf_flow_tool_depth = depth
		frappe.flags.huf_flow_tool_ancestry = ancestry


def _output_of(run) -> object:
	try:
		ctx = json.loads(run.context_json) if run.context_json else {}
	except (TypeError, ValueError):
		return None
	return ctx.get("output", ctx) if isinstance(ctx, dict) else ctx


def build_flow_binding_tools(agent, agent_run_id: str | None = None) -> list:
	bound_flows = get_bound_flows_for_agent(getattr(agent, "name", None))
	return [_make_tool(b) for b in bound_flows]


def _make_tool(bound: BoundFlow):
	import asyncio

	from agents import FunctionTool

	async def on_invoke_tool(ctx=None, args_json: str | None = None) -> str:
		try:
			if args_json is None and isinstance(ctx, str):
				args_json, ctx = ctx, None
			inner = getattr(ctx, "context", None)
			approved = bool(isinstance(inner, dict) and bound.tool_name in (inner.get("approved_tools") or []))
			result = await asyncio.to_thread(invoke_bound_flow, bound, json.loads(args_json or "{}"), approved=approved)
			return json.dumps(result, default=str)
		except Exception as exc:  # noqa: BLE001
			return json.dumps(_fail("error", str(exc)))

	return FunctionTool(
		name=bound.tool_name,
		description=bound.description,
		params_json_schema=bound.input_schema,
		on_invoke_tool=on_invoke_tool,
		strict_json_schema=False,
	)
