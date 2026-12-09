"""Round 8 live procedure checks: foreach, parallel, approval gate, agent -> procedure orchestration with real models.
Run with the bench python from <bench>/sites via qa_exec.py:  qa_exec.py SITE r8_proc.run '{"stage": "graphs"}'
Prints R8:: JSON lines. Keys come from the site's AI Provider rows (seeded by use-llm); nothing secret is printed."""
import json, time, traceback
import frappe


def out(tag, obj):
	print("R8::" + tag + " " + json.dumps(obj, default=str), flush=True)


def limits(**o):
	d = dict(max_nodes=30, max_rows=1000, max_output_bytes=200000, max_parallel_calls=2, max_foreach_iterations=3,
		max_external_calls=10, max_writes=0, max_wall_time_ms=60000, fail_closed=True)
	d.update(o); return d


def contract(inp, read=("ToDo",), write=(), **lim):
	return {"input_schema": inp, "output_schema": {"type": "object"}, "applies_when": [],
		"permission_envelope": {"read": [{"doctype": d} for d in read], "write": [{"doctype": d} for d in write], "http": "none", "code": "none"},
		"limits": limits(**lim)}


def node(i, t, cfg, nxt=None):
	n = {"id": i, "type": t, "config": cfg}
	if nxt: n["next"] = nxt
	return n


def make_proc(pid, name, nodes, inp, **ck):
	from huf.ai.graph.executor import fingerprint
	g = {"schema_version": "1.0.0", "profile": "procedure", "entry": nodes[0]["id"], "nodes": nodes, "contract": contract(inp, **ck)}
	g["fingerprint"] = fingerprint(g)
	for n in frappe.get_all("Agent Procedure", {"procedure_id": pid}, pluck="name"):
		frappe.db.delete("Agent Procedure Run", {"procedure": n}); frappe.db.delete("Agent Procedure Binding", {"procedure": n})
		frappe.delete_doc("Agent Procedure", n, force=1, ignore_permissions=True)
	if frappe.flags.currently_saving is None: frappe.flags.currently_saving = []
	d = frappe.get_doc({"doctype": "Agent Procedure", "procedure_id": pid, "procedure_name": name, "status": "Active", "definition_json": frappe.as_json(g)})
	d.insert(ignore_permissions=True); frappe.db.commit(); return d


def dump_run(name):
	r = frappe.get_doc("Agent Procedure Run", name)
	steps = [{k: s.get(k) for k in ("node_id", "node_type", "status", "attempt", "error", "started_at", "completed_at")} for s in r.steps]
	return {"run": r.name, "status": r.status, "failed_step": r.failed_step, "error": (r.error or "")[:500], "output": (r.output_payload or "")[:700], "steps": steps}


def run_proc(proc, payload):
	from huf.ai.graph.procedure_runtime import run_agent_procedure_run
	r = frappe.get_doc({"doctype": "Agent Procedure Run", "procedure": proc.name, "input_payload": frappe.as_json(payload)}).insert(ignore_permissions=True)
	frappe.db.commit()
	try: run_agent_procedure_run(r.name)
	except Exception: out("run_exception", traceback.format_exc()[-900:])
	frappe.db.commit(); return dump_run(r.name)


def graphs():
	frappe.set_user("Administrator")
	obj = {"type": "object", "properties": {"priorities": {"type": "array", "items": {"type": "string"}}}, "required": ["priorities"]}
	# foreach: one qa_list_todos call per priority
	nodes = [
		node("each", "foreach", {"items": {"$from": "input.priorities"}, "body": ["by_prio"], "max_iterations": 3, "on_item_error": "fail", "collect": {"$from": "by_prio.result"}}, "done"),
		node("by_prio", "tool.call", {"tool_id": "qa_list_todos", "input": {"filters": {"priority": {"$from": "foreach.item"}}, "fields": ["description", "priority"], "limit": 5}}),
		node("done", "output", {"value": {"groups": {"$from": "each"}}}),
	]
	p = make_proc("r8_foreach", "R8 foreach", nodes, obj)
	out("foreach_run", run_proc(p, {"priorities": ["High", "Low"]}))
	out("foreach_over_cap", run_proc(p, {"priorities": ["High", "Low", "Medium", "High"]}))
	# parallel: two branches
	nodes = [
		node("fan", "parallel", {"branches": [["hi"], ["lo"]], "join": "all", "max_parallel_calls": 2, "on_branch_error": "fail"}, "done"),
		node("hi", "tool.call", {"tool_id": "qa_list_todos", "input": {"filters": {"priority": "High"}, "fields": ["description"], "limit": 5}}),
		node("lo", "tool.call", {"tool_id": "qa_list_todos", "input": {"filters": {"priority": "Low"}, "fields": ["description"], "limit": 5}}),
		node("done", "output", {"value": {"high": {"$from": "hi.result"}, "low": {"$from": "lo.result"}}}),
	]
	p = make_proc("r8_parallel", "R8 parallel", nodes, {"type": "object"}, max_parallel_calls=2)
	out("parallel_run", run_proc(p, {}))
	# approval-gated tool inside a procedure (must fail closed, no ToDo)
	before = frappe.db.count("ToDo", {"description": ["like", "r8 proc approval%"]})
	nodes = [node("w", "tool.call", {"tool_id": "r8_confirm_todo", "input": {"description": "r8 proc approval probe"}}, "done"), node("done", "output", {"value": {"w": {"$from": "w.result"}}})]
	p = make_proc("r8_approval", "R8 approval", nodes, {"type": "object"}, write=("ToDo",), max_writes=1)
	res = run_proc(p, {})
	out("approval_run", {**res, "todos_before": before, "todos_after": frappe.db.count("ToDo", {"description": ["like", "r8 proc approval%"]}),
		"approvals_parked": frappe.db.count("Agent Tool Call", {"tool": "r8_confirm_todo", "status": ["in", ["Awaiting Approval", "Pending"]]})})


def bind_and_run(prompt="Use the procedure tool to list my High and Low priority todos, then summarise in one sentence."):
	frappe.set_user("Administrator")
	from huf.ai.agent.integration import run_agent_sync
	p = frappe.get_doc("Agent Procedure", frappe.db.get_value("Agent Procedure", {"procedure_id": "r8_foreach"}, "name"))
	for pk, prov, model in (("g", "Google", "gemini-3-flash-preview"), ("a", "Anthropic", "claude-haiku-4-5"), ("o", "OpenAI", "gpt-4o-mini")):
		an = f"r8-proc-{pk}"
		if not frappe.db.exists("Agent", an):
			ag = frappe.get_doc({"doctype": "Agent", "agent_name": an, "provider": prov, "model": model, "allow_chat": 1, "instructions": "You answer using the bound procedure tool; never guess data."}).insert(ignore_permissions=True)
			frappe.get_doc({"doctype": "Agent Procedure Binding", "target_type": "Agent Procedure", "agent": ag.name, "procedure": p.name, "enabled": 1, "priority": 1}).insert(ignore_permissions=True)
			frappe.db.commit()
		t0 = time.time()
		try:
			res = run_agent_sync(agent_name=an, prompt=prompt, now=True)
			frappe.db.commit()
			rid = res.get("agent_run_id") or res.get("agent_run")
			tcs = frappe.get_all("Agent Tool Call", filters={"agent_run": rid} if rid else {"agent": an}, fields=["tool", "status", "agent_procedure_run", "error_message"], limit=10) if rid else []
			prs = [dump_run(x) for x in frappe.get_all("Agent Procedure Run", {"procedure": p.name}, pluck="name", order_by="creation desc", limit=1)]
			out(f"orchestration_{pk}", {"success": res.get("success"), "response": str(res.get("response"))[:400], "error": res.get("error"), "tool_calls": tcs, "last_procedure_run": prs, "secs": round(time.time() - t0, 1)})
		except Exception:
			out(f"orchestration_{pk}", {"exception": traceback.format_exc()[-700:]})


def run(stage="graphs"):
	{"graphs": graphs, "bind": bind_and_run}[stage]()
