"""Whole-solution manifest, test and deploy plan for the Hub flow builder (T06-PR9).

A "solution" built in one Hub conversation is recorded on the existing ``Solution`` DocType (no second
manifest store): flows are linked through ``Flow Definition.solution`` and the conversation keeps only a
small pointer (``conversation_data._hub_solution``). Agents and apps come from the conversation's bounded
``_recent_resources`` list plus the solution's primary agent.

* ``get_solution_plan``: the manifest. Read-only unless ``confirm`` is true and flows are named to adopt.
* ``test_solution``: validates every flow, dry-runs flows in TEST mode (nothing real), smoke-checks agents
  statically (no model call), validates app capabilities. No side effects.
* ``deploy_solution_plan``: ordered steps, each routed to its own existing gate. It never changes anything:
  there is no "deploy everything" mutation and nothing here publishes.

All entry points go through the flow-builder gate (kill switch + builder roles) and reading a conversation
needs read permission on it, so one user's conversation never leaks to another.
"""

from __future__ import annotations

import json

import frappe
from frappe import _

POINTER_KEY = "_hub_solution"
MAX_MEMBERS = 50  # per kind
MAX_DRY_RUNS = 10
TITLE_PREFIX = "Hub build "
STEP_ORDER = ("agent", "flow", "app")


# ---------------------------------------------------------------- conversation access


def _conversation(conversation_id) -> str:
	"""The conversation name, if it exists and the caller may read it. Same answer for missing and unreadable."""
	if not conversation_id or not frappe.db.exists("Agent Conversation", conversation_id):
		frappe.throw(_("Conversation not found"), frappe.DoesNotExistError)
	if not frappe.has_permission("Agent Conversation", "read", doc=conversation_id):
		frappe.throw(_("Conversation not found"), frappe.DoesNotExistError)
	return conversation_id


def _data(conversation_id) -> dict:
	from huf.ai.tools.builder import _get_conversation_data

	return _get_conversation_data(conversation_id)


def _pointer(conversation_id) -> str | None:
	name = _data(conversation_id).get(POINTER_KEY)
	return name if isinstance(name, str) and frappe.db.exists("Solution", name) else None


def _recent_names(conversation_id, resource_type) -> list[str]:
	recent = _data(conversation_id).get("_recent_resources")
	names = []
	for entry in recent if isinstance(recent, list) else []:
		if isinstance(entry, dict) and entry.get("type") == resource_type and entry.get("name") not in names:
			names.append(entry.get("name"))
	return [n for n in names if isinstance(n, str)]


# ---------------------------------------------------------------- manifest


def _readable(doctype, name) -> bool:
	return bool(name) and frappe.db.exists(doctype, name) and frappe.has_permission(doctype, "read", doc=name)


def _flow_rows(solution) -> list[dict]:
	if not solution:
		return []
	rows = frappe.get_all(
		"Flow Definition",
		filters={"solution": solution},
		fields=["name", "flow_name", "status", "owner_app"],
		order_by="creation asc",
		limit_page_length=MAX_MEMBERS,
	)
	return [r for r in rows if frappe.has_permission("Flow Definition", "read", doc=r["name"])]


def _agent_entry(name) -> dict:
	agent = frappe.db.get_value("Agent", name, ["disabled", "provider", "model"], as_dict=True)
	tools = frappe.get_all("Agent Tool", filters={"parent": name, "parenttype": "Agent"}, pluck="tool", limit_page_length=200)
	tables = sorted(
		{
			ref
			for ref in frappe.get_all(
				"Agent Tool Function",
				filters={"name": ["in", tools or [""]]},
				pluck="reference_doctype",
			)
			if ref and str(ref).startswith("HF ")
		}
	)
	return {"name": name, "disabled": bool(agent.disabled), "tools": tools, "tables": tables}


def build_manifest(conversation_id) -> dict:
	"""The solution recorded for this conversation, bounded to ``MAX_MEMBERS`` per kind. Read-only."""
	_conversation(conversation_id)
	solution = _pointer(conversation_id)
	flows = _flow_rows(solution)
	agent_names = _recent_names(conversation_id, "agent")
	if solution:
		primary = frappe.db.get_value("Solution", solution, "primary_agent")
		if primary and primary not in agent_names:
			agent_names.append(primary)
	app_names = _recent_names(conversation_id, "app")
	apps = []
	for app_id in [a for a in app_names if _readable("HUF App", a)][:MAX_MEMBERS]:
		row = frappe.db.get_value("HUF App", app_id, ["agent", "enabled"], as_dict=True)
		apps.append({"app_id": app_id, "agent": row.agent, "enabled": bool(row.enabled)})
		if row.agent and row.agent not in agent_names:
			agent_names.append(row.agent)
	agents = [_agent_entry(a) for a in agent_names if _readable("Agent", a)][:MAX_MEMBERS]
	tools = sorted({t for a in agents for t in a["tools"]})
	tables = sorted({t for a in agents for t in a["tables"]})
	return {
		"conversation_id": conversation_id,
		"solution": solution,
		"agents": agents,
		"flows": [
			{"flow_id": r["name"], "name": r["flow_name"], "status": r["status"], "owner_app": r["owner_app"]}
			for r in flows
		],
		"apps": apps,
		"tools": tools,
		"tables": tables,
		"truncated": len(flows) >= MAX_MEMBERS or len(agent_names) > MAX_MEMBERS or len(app_names) > MAX_MEMBERS,
	}


# ---------------------------------------------------------------- adopting flows


def _adoptable(flow_ids, solution) -> list[str]:
	"""Validate every flow to adopt; raises on the first one the caller may not link."""
	from huf.ai.tools.hub.flow_builder import _readable_flow

	if not isinstance(flow_ids, list) or not flow_ids:
		frappe.throw(_("flow_ids must be a non-empty list"), frappe.ValidationError)
	if len(flow_ids) > MAX_MEMBERS:
		frappe.throw(_("At most {0} flows can be added at once").format(MAX_MEMBERS), frappe.ValidationError)
	ids = []
	for flow_id in flow_ids:
		doc = _readable_flow(flow_id)
		if doc.get("owner_app"):
			frappe.throw(_("A flow that belongs to an app cannot be added to a solution."), frappe.ValidationError)
		if not frappe.has_permission("Flow Definition", "write", doc=doc):
			frappe.throw(_("You may not change flow {0}").format(doc.name), frappe.PermissionError)
		if doc.get("solution") and doc.solution != solution:
			frappe.throw(_("Flow {0} already belongs to another solution.").format(doc.name), frappe.ValidationError)
		if doc.name not in ids:
			ids.append(doc.name)
	return ids


def _ensure_solution(conversation_id) -> str:
	name = _pointer(conversation_id)
	if name:
		return name
	if not frappe.has_permission("Solution", "create"):
		frappe.throw(_("You are not allowed to create solutions"), frappe.PermissionError)
	# Paused and in test mode: the record only groups what was built, it routes no gateway traffic.
	doc = frappe.get_doc(
		{
			"doctype": "Solution",
			"title": f"{TITLE_PREFIX}{conversation_id}"[:140],
			"purpose": "custom",
			"test_mode": 1,
			"status": "Paused",
			"description": "Grouping record created by the Hub for one build conversation.",
		}
	)
	doc.insert()
	data = _data(conversation_id)
	data[POINTER_KEY] = doc.name
	frappe.db.set_value(
		"Agent Conversation", conversation_id, "conversation_data", json.dumps(data, ensure_ascii=False, indent=2)
	)
	return doc.name


def adopt_flows(conversation_id, flow_ids, confirm=False) -> dict:
	"""Link flows to this conversation's solution. ``confirm`` false previews and writes nothing."""
	_conversation(conversation_id)
	solution = _pointer(conversation_id)
	ids = _adoptable(flow_ids, solution)
	if not confirm:
		return {"applied": False, "would_add": ids}
	solution = _ensure_solution(conversation_id)
	for flow_id in ids:
		frappe.db.set_value("Flow Definition", flow_id, "solution", solution, update_modified=False)
	return {"applied": True, "added": ids, "solution": solution}


# ---------------------------------------------------------------- tools


def _gate():
	from huf.ai.tools.hub.flow_builder import _require_flow_builder

	_require_flow_builder()


def get_solution_plan(conversation_id=None, flow_ids=None, confirm=None, **_kwargs):
	"""The solution manifest for this conversation. Naming ``flow_ids`` adds them (preview unless ``confirm``)."""
	from huf.ai.tools.builder import _as_bool

	_gate()
	_conversation(conversation_id)
	adoption = None
	if flow_ids:
		if isinstance(flow_ids, str):
			flow_ids = [f.strip() for f in flow_ids.split(",") if f.strip()]
		adoption = adopt_flows(conversation_id, flow_ids, _as_bool(confirm))
	result = {"ok": True, "manifest": build_manifest(conversation_id)}
	if adoption:
		result["adoption"] = adoption
	return result


def _check(kind, name, check, ok, detail=None, **extra) -> dict:
	return {"kind": kind, "name": name, "check": check, "ok": bool(ok), "detail": detail, **extra}


def _test_flow(flow_id, dry_runs_left) -> list[dict]:
	from huf.ai.flow.builder import testing
	from huf.ai.tools.hub.flow_builder import _readable_flow, build_validation_report

	doc = _readable_flow(flow_id)
	graph = frappe.parse_json(doc.definition_json) if doc.definition_json else {}
	graph = graph if isinstance(graph, dict) else {}
	report = build_validation_report(doc, graph, "publish")
	valid = bool(report.get("ok"))
	blocking = [
		*(report.get("errors") or []), *(report.get("issues") or []), *(report.get("permission_gaps") or []),
	]
	rows = [
		_check(
			"flow", flow_id, "validate", valid,
			None if valid else f"{len(blocking)} problem(s) block publishing",
			problems=blocking[:10],
		)
	]
	if not valid:
		rows.append(_check("flow", flow_id, "dry_run", False, "skipped: fix validation first", skipped=True))
		return rows
	if dry_runs_left <= 0:
		rows.append(_check("flow", flow_id, "dry_run", True, "skipped: dry-run limit reached", skipped=True))
		return rows
	try:
		scenarios = testing.generate_payloads(doc, graph, 1).get("scenarios") or []
		payload = scenarios[0].get("payload") if scenarios else {}
		run = testing.dry_run(doc, graph, payload, wait=True)
	except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError) as exc:
		rows.append(_check("flow", flow_id, "dry_run", False, str(exc)))
		return rows
	paused = bool(run.get("waiting_for"))
	rows.append(
		_check(
			"flow", flow_id, "dry_run", run.get("ok") or paused,
			("paused: waiting for " + str(run.get("waiting_for"))[:200]) if paused else run.get("error"),
			status=run.get("status"), flow_run_id=run.get("flow_run_id"), run_mode=run.get("run_mode"),
		)
	)
	rows[-1]["ran"] = True
	return rows


def _test_agent(agent) -> list[dict]:
	"""Static smoke: configured and every attached tool still exists. No model call, nothing is run."""
	doc = frappe.get_doc("Agent", agent["name"])
	missing = [t for t in agent["tools"] if not frappe.db.exists("Agent Tool Function", t)]
	configured = bool(doc.provider and doc.model and (doc.instructions or "").strip())
	return [
		_check("agent", doc.name, "configured", configured, None if configured else "provider, model and instructions are needed"),
		_check("agent", doc.name, "tools_exist", not missing, f"missing tools: {', '.join(missing)}" if missing else None),
	]


def _test_app(app) -> list[dict]:
	from huf.ai.app_seeding.app_capabilities import validate_app_capabilities

	row = frappe.db.get_value("HUF App", app["app_id"], ["agent", "capabilities"], as_dict=True)
	if not row.agent or not frappe.db.exists("Agent", row.agent):
		return [_check("app", app["app_id"], "capabilities", False, "the app has no existing agent")]
	try:
		caps = json.loads(row.capabilities) if row.capabilities else {}
	except (TypeError, ValueError):
		return [_check("app", app["app_id"], "capabilities", False, "capabilities is not valid JSON")]
	errors = validate_app_capabilities(caps if isinstance(caps, dict) else {}, frappe.get_doc("Agent", row.agent))
	return [_check("app", app["app_id"], "capabilities", not errors, "; ".join(errors) or None)]


def test_solution(conversation_id=None, **_kwargs):
	"""Validate and dry-run the whole solution. Flows run in TEST mode only; agents are never run."""
	_gate()
	manifest = build_manifest(conversation_id)
	checks, dry_runs = [], MAX_DRY_RUNS
	for flow in manifest["flows"]:
		rows = _test_flow(flow["flow_id"], dry_runs)
		dry_runs -= sum(1 for r in rows if r.get("ran"))
		checks += rows
	for agent in manifest["agents"]:
		checks += _test_agent(agent)
	for app in manifest["apps"]:
		checks += _test_app(app)
	failed = [c for c in checks if not c["ok"]]
	return {
		"ok": not failed and bool(checks),
		"empty": not checks,
		"checks": checks,
		"failed": len(failed),
		"note": "Flows were run in test mode (sends and changes simulated). Agents were checked, not run. Nothing was published.",
	}


def _step(order, kind, name, tool, args, gate, ready, reason=None, **extra) -> dict:
	return {
		"order": order, "kind": kind, "name": name, "tool": tool, "args": args,
		"gate": gate, "ready": ready, "reason": reason, **extra,
	}


def deploy_solution_plan(conversation_id=None, **_kwargs):
	"""Ordered deploy steps (agents, flows, apps), each with its own gate. Read-only: nothing is executed."""
	from huf.ai.flow.builder import publish

	_gate()
	manifest = build_manifest(conversation_id)
	steps = []

	def add(*args, **kwargs):
		steps.append(_step(len(steps) + 1, *args, **kwargs))

	for agent in manifest["agents"]:
		if agent["disabled"]:
			add("agent", agent["name"], "publish_agent", {"agent_name": agent["name"], "confirm": True},
				"confirm", True, "Preview with confirm=false first.")
	for flow in manifest["flows"]:
		if flow["status"] == "Active" or flow["owner_app"]:
			continue
		pkg = publish.prepare_publish(flow["flow_id"])
		add("flow", flow["flow_id"], "publish_flow_draft",
			{"flow_id": flow["flow_id"], "fingerprint": pkg["fingerprint"]},
			"parked_approval", bool(pkg["publishable"]),
			None if pkg["publishable"] else "Fix the validation problems (validate_flow_draft) first.",
			preview_tool="preview_flow_publish", sensitive=pkg["sensitive"])
	for app in manifest["apps"]:
		if not app["enabled"]:
			add("app", app["app_id"], "install_app", {"app_id": app["app_id"], "confirm": True},
				"confirm", True, "Preview with confirm=false first.")
	return {
		"ok": True,
		"executes_nothing": True,
		"steps": steps,
		"note": "Run each step with its own tool. Flow publishing is parked until the user approves it in the chat.",
	}
