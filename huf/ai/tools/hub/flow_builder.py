"""Hub flow-builder tools: discovery (T06-PR1, read-only) and Draft create / patch / fork (T06-PR2).

Every handler goes through ``_require_flow_builder``: the site kill-switch
``huf_hub_flow_builder_enabled`` (default on) and the builder roles. The gate
applies to reads as well, because the Hub is a privileged caller. Per-flow and
per-DocType permission checks happen again inside ``huf.ai.flow.builder.discovery``.
"""

import frappe
from frappe import _

from huf.ai.flow.builder import discovery, flow_lookup, service
from huf.ai.tools.builder import BUILDER_ROLES, _as_bool, _parse_list

KILL_SWITCH_KEY = "huf_hub_flow_builder_enabled"
_OFF_VALUES = (0, "0", False, "false", "False", "no", "off")


def flow_builder_enabled() -> bool:
	"""True unless the site config turns the flow builder off (missing key means on)."""
	value = frappe.conf.get(KILL_SWITCH_KEY, 1)
	return value not in _OFF_VALUES


def _require_flow_builder():
	"""Throw unless the flow builder is switched on and the session user holds a builder role."""
	if not flow_builder_enabled():
		frappe.throw(_("The flow builder is turned off on this site."), frappe.PermissionError)
	if not set(frappe.get_roles()) & set(BUILDER_ROLES):
		frappe.throw(
			_("Only System Managers or Huf Managers can use the flow builder."),
			frappe.PermissionError,
		)


def list_flows(status=None, query=None, limit=None, **_kwargs):
	_require_flow_builder()
	return discovery.list_flows(status=status, query=query, limit=limit or discovery.MAX_ROWS)


def get_flow(flow_id=None, **_kwargs):
	_require_flow_builder()
	return discovery.get_flow(flow_id)


def list_flow_node_types(category=None, query=None, **_kwargs):
	_require_flow_builder()
	return discovery.list_node_types(category=category, query=query)


def describe_flow_node_type(type=None, **_kwargs):
	_require_flow_builder()
	return discovery.describe_node_type(type)


def list_gateways(query=None, limit=None, **_kwargs):
	_require_flow_builder()
	return discovery.list_gateways(query=query, limit=limit or discovery.MAX_ROWS)


def list_flow_step_tools(query=None, limit=None, **_kwargs):
	_require_flow_builder()
	return discovery.list_step_tools(query=query, limit=limit or discovery.MAX_ROWS)


def describe_doctype_for_flow(doctype=None, **_kwargs):
	_require_flow_builder()
	return discovery.describe_doctype_for_flow(doctype)


def get_flow_data_catalog(flow_id=None, node_id=None, **_kwargs):
	_require_flow_builder()
	return discovery.get_flow_data_catalog(flow_id, node_id)


def create_flow_draft(name=None, description=None, category=None, ops=None, trigger=None, confirm=None, **_kwargs):
	"""New Draft flow; ``trigger`` ({kind, config}) replaces the unset trigger, ``ops`` shape the rest. Saved only with confirm=true."""
	_require_flow_builder()
	parsed = _parse_list(ops, "ops") if ops else None
	result = service.create_flow_draft(
		name or "", description or "", category or "", parsed,
		confirm=_as_bool(confirm), trigger=trigger,
	)
	return _draft_card(result)


def update_flow_draft(flow_id=None, ops=None, confirm=None, trigger=None, **_kwargs):
	"""Apply patch operations to a Draft flow. Saved only with confirm=true; otherwise a preview and nothing is written."""
	_require_flow_builder()
	parsed = _parse_list(ops, "ops") if ops else None
	return _draft_card(service.update_flow_draft(flow_id, parsed, confirm=_as_bool(confirm), trigger=trigger))


def fork_flow_to_draft(flow_id=None, **_kwargs):
	"""Copy a flow (Active and Archived included) into a new Draft."""
	_require_flow_builder()
	return _draft_card(service.fork_flow_to_draft(flow_id))


VALIDATION_MODES = ("draft", "publish")


def validate_flow_draft(flow_id=None, mode="publish", **_kwargs):
	"""One report for a flow: structure, unfinished items, sensitive steps, permission gaps, preflight, fix ops.

	Read-only. ``mode`` "publish" (default) is strict; "draft" reports the same problems as warnings where a
	draft may stay unfinished. Only a flow the caller can read is checked, and a missing or unreadable flow
	gives the same "not found" answer.
	"""
	_require_flow_builder()
	if mode not in VALIDATION_MODES:
		frappe.throw(_("mode must be draft or publish"), frappe.ValidationError)
	doc = _readable_flow(flow_id)
	graph = frappe.parse_json(doc.definition_json) if doc.definition_json else {}
	graph = graph if isinstance(graph, dict) else {}
	return _with_render(build_validation_report(doc, graph, mode), "flow_validation", flow_id)


def generate_flow_test_payload(flow_id=None, scenarios=None, **_kwargs):
	"""Sample trigger payloads (typical, minimal, edge) for a flow, built from its trigger and DocType fields. Read-only."""
	from huf.ai.flow.builder import testing

	_require_flow_builder()
	doc = _readable_flow(flow_id)
	graph = frappe.parse_json(doc.definition_json) if doc.definition_json else {}
	count = testing.DEFAULT_SCENARIOS if scenarios in (None, "") else _as_count(scenarios)
	return testing.generate_payloads(doc, graph if isinstance(graph, dict) else {}, count)


def dry_run_flow(flow_id=None, payload=None, wait=True, **_kwargs):
	"""Run a flow in TEST mode only: sends and changes are simulated, reads use real data under your permissions.

	There is no mode argument. Approval steps pause the run and are reported, never approved here.
	"""
	from huf.ai.flow.builder import testing

	_require_flow_builder()
	doc = _readable_flow(flow_id)
	graph = frappe.parse_json(doc.definition_json) if doc.definition_json else {}
	result = testing.dry_run(doc, graph if isinstance(graph, dict) else {}, payload, wait=_as_bool(True if wait is None else wait))
	return _with_render(result, "flow_dry_run", flow_id)


def preview_flow_publish(flow_id=None, **_kwargs):
	"""What publishing would change: structured diff against the live version, validation, sensitive steps and a
	fingerprint to pass to ``publish_flow_draft``. Read-only."""
	from huf.ai.flow.builder import publish

	_require_flow_builder()
	return _with_render(publish.prepare_publish(flow_id), "flow_diff", flow_id)


def publish_flow_draft(flow_id=None, fingerprint=None, **_kwargs):
	"""Publish a flow (status Active). Always parked for the requesting user's approval; bound to the draft as it is when asked; a wrong
	fingerprint is refused before any approval is requested. There is no confirm argument."""
	from huf.ai.flow.builder import publish

	_require_flow_builder()
	return publish.publish_approved(flow_id, fingerprint)


DRAFT_CARD_KEYS = (
	"flow_id", "flow_name", "status", "user_message", "is_draft_copy", "original_flow_id", "original_trigger",
	"original_still_active", "needs_setup", "validation_problems", "publishable", "warnings",
)


def _draft_card(result):
	"""Card envelope for a saved or forked draft (a failed or preview-only result stays plain)."""
	if not isinstance(result, dict) or not result.get("ok") or not result.get("flow_id"):
		return result
	if "saved" in result and not result.get("saved"):
		return result
	return _with_render(result, "flow_draft", result["flow_id"])


def _with_render(result, kind: str, flow_id):
	"""Add the chat-card envelope (``render: {kind, data}``) as a non-breaking extra key."""
	if not isinstance(result, dict):
		return result
	if kind == "flow_diff":
		data = {"flow_id": flow_id, "flow_url": flow_lookup.flow_url(flow_id), "diff": result.get("diff"), "validation": result.get("validation"), "user_message": result.get("user_message")}
	elif kind == "flow_draft":
		data = {k: result.get(k) for k in DRAFT_CARD_KEYS if k in result}
		data["flow_url"] = flow_lookup.flow_url(flow_id)
	else:
		data = {**{k: v for k, v in result.items() if k != "render"}, "flow_id": flow_id, "flow_url": flow_lookup.flow_url(flow_id)}
	return {**result, "render": {"kind": kind, "data": data}}


def _as_count(value) -> int:
	try:
		return int(value)
	except (TypeError, ValueError):
		frappe.throw(_("scenarios must be a number"), frappe.ValidationError)


def _readable_flow(flow_id):
	from huf.ai.flow.app_scope.api_guards import guard_flow

	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		flow_lookup.throw_not_found(flow_id)
	guard_flow(flow_id, "view")
	doc = frappe.get_doc("Flow Definition", flow_id)
	if not frappe.has_permission("Flow Definition", "read", doc=doc):
		frappe.throw(_("Flow not found"), frappe.DoesNotExistError)
	return doc


def build_validation_report(doc, graph: dict, mode: str) -> dict:
	"""Collect findings from the existing checks and hand them to ``report.assemble``. Writes nothing."""
	from huf.ai.flow.builder import report
	from huf.ai.flow.publish_guard import sensitive_nodes
	from huf.ai.flow.runs.preflight import run_preflight
	from huf.ai.graph.error_copy import describe_error
	from huf.ai.graph.validation.flow_validation import validate_flow

	validation = validate_flow(graph, mode, check_people=False, flow_id=doc.name, check_triggers=True)
	errors = [
		report.item(e.node_id, e.field, e.code, describe_error(graph, e)) for e in validation.errors
	]
	issues = [report.item(i.node_id, i.field, i.code, i.message) for i in validation.issues]
	preflight = [
		{"node_id": f.node_id, "code": f.code, "severity": f.severity}
		for f in run_preflight(graph, doc.name)
	]
	return report.assemble(
		mode=mode,
		errors=errors,
		issues=issues,
		sensitive=sensitive_nodes(graph),
		preflight=preflight,
		permission_gaps=permission_gaps(doc, graph),
	)


def permission_gaps(doc, graph: dict) -> list[dict]:
	"""Rows for steps the session user or the flow's run identity cannot use. Existence is never leaked:
	an agent or DocType the caller cannot read is reported as "not accessible", not as missing."""
	from huf.ai.flow.builder import report
	from huf.ai.graph.permissions import default_tool_classifier

	user = frappe.session.user
	run_as = doc.get("owner") or user
	rows = []
	for node in graph.get("nodes") or []:
		if not isinstance(node, dict):
			continue
		config = node.get("config") if isinstance(node.get("config"), dict) else {}
		node_id, kind = node.get("id"), node.get("type")
		if kind == "agent.run":
			gap = _agent_gap(config.get("agent"))
			if gap:
				rows.append(report.item(node_id, "config.agent", gap, report.permission_message(gap)))
		elif kind == "tool.call" and config.get("tool_id"):
			tool_id = config["tool_id"]
			if not frappe.db.exists("Agent Tool Function", tool_id):
				rows.append(
					report.item(node_id, "config.tool_id", "TOOL_NOT_FOUND", report.permission_message("TOOL_NOT_FOUND"))
				)
				continue
			perm = default_tool_classifier(tool_id)
			if perm.doctype and perm.ptype:
				for who, code in ((user, "PERMISSION_DENIED"), (run_as, "RUN_IDENTITY_DENIED")):
					if not frappe.has_permission(perm.doctype, perm.ptype, user=who):
						msg = report.permission_message(code, ptype=perm.ptype, doctype=perm.doctype)
						rows.append(report.item(node_id, "config.tool_id", code, msg))
						break
		elif kind == "trigger.doc-event" and config.get("doctype"):
			doctype = config["doctype"]
			if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
				msg = report.permission_message("DOCTYPE_NOT_ACCESSIBLE", doctype=doctype)
				rows.append(report.item(node_id, "config.doctype", "DOCTYPE_NOT_ACCESSIBLE", msg))
	return rows


def _agent_gap(agent_name):
	"""``None`` when the agent is usable by the caller, else the gap code. Unreadable and missing look the same."""
	if not agent_name:
		return None
	try:
		agent = frappe.get_doc("Agent", agent_name)
		if not frappe.has_permission("Agent", "read", doc=agent):
			return "AGENT_NOT_ACCESSIBLE"
	except (frappe.DoesNotExistError, frappe.PermissionError):
		return "AGENT_NOT_ACCESSIBLE"
	return "AGENT_DISABLED" if agent.get("disabled") else None


TRACE_ROWS = 50
TRACE_TEXT = 300


def _json_graph(raw) -> dict:
	graph = frappe.parse_json(raw) if isinstance(raw, str) and raw else (raw or {})
	return graph if isinstance(graph, dict) else {}


def _readable_run(flow_run_id):
	"""The run when the caller may read it (same guards as ``get_flow_run``); otherwise "not found" or refused."""
	from huf.ai.flow.app_scope.api_guards import guard_run
	from huf.ai.flow.runs.access import require_run_access

	if not flow_run_id or not frappe.db.exists("Agent Flow Run", flow_run_id):
		frappe.throw(_("Run not found"), frappe.DoesNotExistError)
	guard_run(flow_run_id, "view")
	require_run_access(flow_run_id, "read")
	return frappe.get_doc("Agent Flow Run", flow_run_id)


def _run_tool_calls(flow_run_id) -> list[dict]:
	"""This run's tool-call rows, earliest first, bounded. Arguments and results are never read."""
	return frappe.get_all(
		"Agent Tool Call",
		filters={"flow_run": flow_run_id},
		fields=["flow_node_id", "tool", "status", "error_message", "effect_class", "exit_status", "duration_ms"],
		order_by="started_at asc, creation asc",
		limit_page_length=TRACE_ROWS,
	)


def _clip(text) -> str | None:
	from huf.ai.flow.support.pii import mask_text

	if not text:
		return None
	masked = mask_text(str(text)) or ""
	return masked if len(masked) <= TRACE_TEXT else masked[: TRACE_TEXT - 1] + "…"


def _run_summary(doc) -> dict:
	return {
		"flow_run_id": doc.name,
		"flow_id": doc.flow_id,
		"flow_version": doc.flow_version,
		"status": doc.status,
		"run_mode": doc.run_mode,
		"trigger_type": doc.trigger_type,
		"current_node_id": doc.current_node_id,
		"started_at": str(doc.started_at) if doc.started_at else None,
		"completed_at": str(doc.completed_at) if doc.completed_at else None,
		"last_error": _clip(doc.last_error),
	}


def get_flow_run_trace(flow_run_id=None, **_kwargs):
	"""Run summary plus the per-step tool-call trace (status, effect, duration, masked error). Read-only."""
	_require_flow_builder()
	doc = _readable_run(flow_run_id)
	titles = _step_titles(doc.flow_id)
	steps = [
		{
			"node_id": row.flow_node_id,
			"step": titles.get(row.flow_node_id) or row.flow_node_id,
			"tool": row.tool,
			"status": row.status,
			"effect_class": row.effect_class,
			"exit_status": row.exit_status,
			"duration_ms": row.duration_ms,
			"error": _clip(row.error_message),
		}
		for row in _run_tool_calls(doc.name)
	]
	return {"ok": True, "run": _run_summary(doc), "steps": steps, "truncated": len(steps) >= TRACE_ROWS}


def _step_titles(flow_id) -> dict:
	from huf.ai.graph.error_copy import step_title

	raw = frappe.db.get_value("Flow Definition", flow_id, "definition_json") if flow_id else None
	graph = _json_graph(raw)
	nodes = graph.get("nodes") if isinstance(graph.get("nodes"), list) else []
	return {n["id"]: step_title(n, n["id"]) for n in nodes if isinstance(n, dict) and n.get("id")}


def diagnose_flow_run(flow_run_id=None, **_kwargs):
	"""Why a run failed: failed step, plain cause, evidence, and a fix only when exact. Proposed ops are validated
	against the flow before they are offered. Read-only; nothing is applied."""
	from huf.ai.flow.builder import diagnosis
	from huf.ai.flow.builder import patch as patch_engine
	from huf.ai.flow.support.node_schemas import build_node_schemas

	_require_flow_builder()
	doc = _readable_run(flow_run_id)
	graph = _json_graph(frappe.db.get_value("Flow Definition", doc.flow_id, "definition_json"))
	run = {
		"name": doc.name,
		"status": doc.status,
		"last_error": _clip(doc.last_error),
		"current_node_id": doc.current_node_id,
	}
	calls = [
		{
			"flow_node_id": row.flow_node_id,
			"tool": row.tool,
			"status": row.status,
			"error_message": _clip(row.error_message),
		}
		for row in _run_tool_calls(doc.name)
	]
	result = diagnosis.diagnose(run, calls, graph)
	ops = result["suggested_patch"]["ops"]
	if ops:
		try:
			patch_engine.apply_ops(graph, ops, build_node_schemas())
		except patch_engine.PatchError:
			ops = []
	result["suggested_patch"] = {"ops": ops}
	result["flow_run_id"] = doc.name
	return result


AGENT_RUN_ROWS = 50


def get_agent_run_trace(run_id=None, **_kwargs):
	"""An Agent Run's status, error and its tool calls (masked, bounded). Same visibility rule as ``get_agent_run_status``."""
	from huf.ai.agent.access import assert_agent_access
	from huf.permissions import has_capability

	_require_flow_builder()
	if not run_id or not frappe.db.exists("Agent Run", run_id):
		frappe.throw(_("Agent run not found"), frappe.DoesNotExistError)
	run = frappe.get_doc("Agent Run", run_id)
	assert_agent_access(frappe.get_doc("Agent", run.agent), user=frappe.session.user)
	owner = frappe.db.get_value("Agent Conversation", run.conversation, "owner") if run.conversation else run.owner
	caller = frappe.session.user
	if caller != owner and "System Manager" not in frappe.get_roles(caller) and not has_capability(caller, "agent.view_all"):
		frappe.throw(_("Not permitted to view this run"), frappe.PermissionError)
	calls = frappe.get_all(
		"Agent Tool Call",
		filters={"agent_run": run.name},
		fields=["tool", "status", "error_message", "exit_status", "duration_ms"],
		order_by="started_at asc, creation asc",
		limit_page_length=AGENT_RUN_ROWS,
	)
	return {
		"ok": True,
		"run": {
			"agent_run_id": run.name,
			"agent": run.agent,
			"status": run.status,
			"error_code": run.error_code,
			"error": _clip(run.error_message),
			"round_count": run.round_count,
			"start_time": str(run.start_time) if run.start_time else None,
			"end_time": str(run.end_time) if run.end_time else None,
		},
		"tool_calls": [
			{
				"tool": c.tool,
				"status": c.status,
				"exit_status": c.exit_status,
				"duration_ms": c.duration_ms,
				"error": _clip(c.error_message),
			}
			for c in calls
		],
		"truncated": len(calls) >= AGENT_RUN_ROWS,
	}
