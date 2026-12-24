# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""MCP tools to list agents, run one and read the answer (``huf_agent_list``, ``huf_agent_run``,
``huf_run_get``, ``huf_guide``), behind the site flag ``huf_mcp_agent_tools`` (off by default).

The v1 API handlers do the work and keep their checks (agent access, credential scope and agent
restriction, conversation ownership). On top of them these tools are stricter in one way: a System
Manager gets no pass, so a caller only continues their own conversations and reads their own runs.
Runs share the active-run limit of ``huf_invoke`` (``limits.reserve_agent_run``).
"""

from __future__ import annotations

import contextlib
import time
from functools import lru_cache
from pathlib import Path

import frappe

from huf.ai.external import audit
from huf.ai.external.capabilities import CapabilityError
from huf.ai.external.limits import release_agent_run, reserve_agent_run, track_agent_run
from huf.ai.external.shaping import safe_error

FLAG = "huf_mcp_agent_tools"
MAX_AGENTS = 100
MAX_AGENT_SCAN = 1000
PAGE = 100
MAX_INPUT_CHARS = 32000
MAX_OUTPUT_CHARS = 64 * 1024
MAX_WAIT = 10
POLL_SECONDS = 0.5
UNFINISHED = ("queued", "running")
GUIDE_TOPICS = ("workflow", "tools", "limits", "queued")
INSTRUCTIONS = (
	"Huf runs AI agents on this site. Find one with huf_agent_list, start it with huf_agent_run, then read "
	"the answer with huf_run_get(run_id, wait_seconds=10) until the status is completed. Pass conversation_id "
	"to continue a conversation. huf_guide explains the workflow and limits."
)


def enabled() -> bool:
	return bool(frappe.conf.get(FLAG))


# ------------------------------------------------------------------ checks and errors
def _require_scope(context, scope: str) -> None:
	scopes = context.credential_scopes
	missing = [s for s in dict.fromkeys(("mcp:read", scope)) if scopes is not None and s not in scopes]
	if missing:
		raise CapabilityError("scope_missing", f"This credential lacks the scope(s): {', '.join(missing)}.")


def _translate(exc: Exception) -> CapabilityError:
	"""A stable refusal for any failure of the reused handlers; raw text is never passed on."""
	from huf.api.v1.errors import AuthorizationError, NotFoundError

	if isinstance(exc, CapabilityError):
		return exc
	if isinstance(exc, NotFoundError):
		return CapabilityError("not_found", exc.message)
	if isinstance(exc, AuthorizationError | frappe.PermissionError):
		return CapabilityError("permission_denied", "You do not have permission to do this.")
	if 429 in (getattr(exc, "status_code", None), getattr(exc, "http_status_code", None)):
		return CapabilityError("rate_limited", "The site is busy or you sent too many requests. Try later.")
	frappe.log_error(title="mcp agent tool failed")
	return CapabilityError("execution_failed", "The request failed. Ask an administrator to check the log.")


def _allowed_by_credential(context, agent: str) -> bool:
	from huf.api.v1.errors import AuthorizationError
	from huf.api.v1.scopes import require_agent_allowed

	try:
		require_agent_allowed(context, agent)
	except AuthorizationError:
		return False
	return True


def _tool(name: str, scope: str, fn):
	"""Handler that checks the flag and scope, audits refusals and turns failures into tool errors."""

	def handler(context, params: dict):
		where = f"@agents.{name}"
		try:
			if not enabled():
				raise CapabilityError("disabled", "Agent tools are not enabled on this site.")
			_require_scope(context, scope)
		except CapabilityError as err:
			audit.emit("deny", context, capability=where, code=err.code)
			raise
		try:
			return fn(context, params)
		except Exception as exc:  # noqa: BLE001 - every failure becomes a tool error
			err = _translate(exc)
			audit.emit("failed", context, capability=where, code=err.code)
			raise err from None

	return handler


# ------------------------------------------------------------------ huf_agent_list
def _accessible_page(user: str, offset: int) -> tuple[list, bool]:
	"""One page of chat-enabled agents this user may access, and whether more rows follow.

	Same steps as ``v1.agents._list_accessible_agents``, which cannot be called here: it does not load
	``allow_all_users`` and passes user and role names where ``check_agent_access`` expects child rows.
	"""
	from huf.ai.agent.access import check_agent_access, is_native_mode

	rows = frappe.get_all(
		"Agent",
		filters={"disabled": 0, "allow_chat": 1},
		fields=["name", "agent_name", "description", "owner", "allow_guest", "allow_all_users", "execution_mode"],
		order_by="name asc",
		limit_start=offset,
		limit_page_length=PAGE,
	)
	names = [row.name for row in rows] or [""]
	allowed = {}
	for doctype, field in (("Agent User", "user"), ("Agent Role", "role")):
		filters = {"parenttype": "Agent", "parent": ("in", names)}
		for child in frappe.get_all(doctype, filters=filters, fields=["parent", field]):
			allowed.setdefault((child.parent, field), []).append(child)
	accessible = []
	for row in rows:
		row.allowed_users = allowed.get((row.name, "user"))
		row.allowed_roles = allowed.get((row.name, "role"))
		if is_native_mode(row.execution_mode) and check_agent_access(row, user):
			accessible.append(row)
	return accessible, len(rows) == PAGE


def _agent_list(context, params: dict) -> dict:
	words = str(params.get("query") or "").lower().split()
	found, offset, more = [], 0, True
	while more and offset < MAX_AGENT_SCAN and len(found) <= MAX_AGENTS:
		rows, more = _accessible_page(context.user, offset)
		offset += PAGE
		for row in rows:
			text = f"{row.name} {row.agent_name or ''} {row.description or ''}".lower()
			if _allowed_by_credential(context, row.name) and all(word in text for word in words):
				found.append({"id": row.name, "name": row.agent_name, "description": row.description})
	audit.emit("discover", context, capability="@agents.list", count=len(found[:MAX_AGENTS]))
	result = {"agents": found[:MAX_AGENTS]}
	if more or len(found) > MAX_AGENTS:
		result["has_more"] = True  # narrow it down with ``query``
	return result


# ------------------------------------------------------------------ huf_agent_run
def _check_agent(context, agent: str):
	"""The agent, if this caller may run it. Unknown, disabled and forbidden look the same."""
	from huf.ai.agent.access import agent_allows_chat, check_agent_access, is_native_mode

	doc = frappe.get_doc("Agent", agent) if frappe.db.exists("Agent", agent) else None
	if (
		doc is None
		or doc.disabled
		or not _allowed_by_credential(context, doc.name)
		or not check_agent_access(doc, context.user)
	):
		raise CapabilityError("not_found", f"Agent '{agent[:64]}' was not found.")
	if not agent_allows_chat(doc) or not is_native_mode(doc.execution_mode):
		raise CapabilityError("agent_unavailable", "This agent is not enabled for chat, so it cannot be run here.")
	return doc


def _check_conversation(context, conversation_id: str, agent_doc) -> None:
	"""Refuse what the runner would otherwise answer from a different or new conversation."""
	row = frappe.db.get_value(
		"Agent Conversation", conversation_id, ["owner", "agent", "is_active"], as_dict=True
	)
	if not row or row.owner != context.user or row.agent != agent_doc.name:
		raise CapabilityError("not_found", "That conversation was not found for this agent.")
	if not row.is_active or not agent_doc.persist_conversation:
		raise CapabilityError(
			"conversation_closed",
			"This conversation cannot be continued. Leave conversation_id out to start a new one.",
		)


def _shape(run_id, conversation_id, status: str, output) -> dict:
	item = {"run_id": run_id, "conversation_id": conversation_id, "status": status, "output": None}
	if status == "completed":
		text = output if isinstance(output, str) or output is None else frappe.as_json(output)
		if text and len(text) > MAX_OUTPUT_CHARS:
			text, item["output_truncated"] = text[:MAX_OUTPUT_CHARS], True
		item["output"] = text
	elif status == "failed":
		item["error"] = safe_error("agent", output or "failed", run_id)
	return item


def _agent_run(context, params: dict) -> dict:
	from huf.api.v1.endpoints.responses import handle_create_response

	agent_doc = _check_agent(context, params["agent"])
	conversation_id = params.get("conversation_id") or None
	if conversation_id:
		_check_conversation(context, conversation_id, agent_doc)
	token = reserve_agent_run(context.user)
	savepoint = "huf_mcp_agent_run"
	try:
		frappe.db.savepoint(savepoint)
		result = handle_create_response(context, agent_doc.name, params["input"], conversation_id)
	except BaseException:
		release_agent_run(context.user, token)
		# A refusal here is still a normal response, which Frappe commits: drop a half-made conversation.
		with contextlib.suppress(Exception):  # the savepoint is gone once the run itself was committed
			frappe.db.rollback(save_point=savepoint)
		raise
	run_id = result["response_id"]
	track_agent_run(context.user, run_id, token)
	item = _shape(run_id, result["conversation_id"], result["status"], result.get("output"))
	audit.emit(
		"invoke", context, capability="@agents.run", agent=agent_doc.name, run_id=run_id, status=item["status"]
	)
	return item


# ------------------------------------------------------------------ huf_run_get
def _read_run(context, run_id: str) -> dict:
	from huf.api.v1.endpoints.runs import handle_get_run

	run = handle_get_run(context, run_id)
	owner = frappe.db.get_value("Agent Conversation", run["conversation_id"], "owner")
	if owner != context.user or not _allowed_by_credential(context, run["agent_id"]):
		raise CapabilityError("not_found", f"Run '{run_id}' was not found.")
	return run


def _watch(context, run_id: str, seconds: int):
	"""Yield the run, then again at each status change, until it ends or the time is up.

	A waiting call occupies a web worker, so a credential may have one at a time; another call does not wait.
	"""
	run = _read_run(context, run_id)
	yield run
	if not seconds or run["status"] not in UNFINISHED:
		return
	slot = frappe.cache.make_key(f"huf:mcp-agents:wait:{context.user}:{context.credential_id}")
	if not frappe.cache.set(slot, "1", ex=MAX_WAIT + 10, nx=True):
		return
	until = time.monotonic() + min(seconds, MAX_WAIT)
	try:
		while run["status"] in UNFINISHED and (left := until - time.monotonic()) > 0:
			time.sleep(min(POLL_SECONDS, left))
			# This call writes nothing. Ending the transaction gives the next read a fresh snapshot.
			frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
			before, run = run["status"], _read_run(context, run_id)
			if run["status"] != before:
				yield run
	finally:
		frappe.cache.delete(slot)


def _wait(context, run_id: str, seconds: int) -> dict:
	"""The run once it has ended or the time is up."""
	*_, run = _watch(context, run_id, seconds)
	return run


def _run_get(context, params: dict) -> dict:
	run = _wait(context, params["run_id"], int(params.get("wait_seconds") or 0))
	item = _shape(run["id"], run["conversation_id"], run["status"], run["output"])
	audit.emit("executed", context, capability="@agents.run_get", run_id=run["id"], status=item["status"])
	return {**item, "agent": run["agent_id"]}


# ------------------------------------------------------------------ streaming
def _follow(context, item: dict, seconds: int):
	"""Yield ``item``, then the same run at each status change. The last item is the tool's result.

	If the run can no longer be read, the last item stands: it holds the run_id the client needs.
	"""
	yield item
	if not seconds or item["status"] not in UNFINISHED:
		return
	status = item["status"]
	try:
		for run in _watch(context, item["run_id"], seconds):
			if run["status"] != status:
				status = run["status"]
				yield {**item, **_shape(run["id"], run["conversation_id"], status, run["output"])}
	except Exception as exc:  # noqa: BLE001 - the response has started, so it must still end normally
		audit.emit("failed", context, capability="@agents.follow", code=_translate(exc).code)
		return
	if status != item["status"]:
		audit.emit("executed", context, capability="@agents.follow", run_id=item["run_id"], status=status)


def _agent_run_stream(context, params: dict):
	"""Start the run now; the returned iterator waits for the answer if the credential may read it."""
	scopes = context.credential_scopes
	may_read = scopes is None or "conversations:read" in scopes
	return _follow(context, _agent_run(context, params), MAX_WAIT if may_read else 0)


def _run_get_stream(context, params: dict):
	item = _run_get(context, {**params, "wait_seconds": 0})
	return _follow(context, item, int(params.get("wait_seconds") or 0))


# ------------------------------------------------------------------ huf_guide
@lru_cache(maxsize=1)
def _guide_text() -> str:
	return (Path(__file__).parent / "guide.md").read_text(encoding="utf-8")


def _guide(context, params: dict) -> str:
	text, topic = _guide_text(), params.get("topic")
	audit.emit("discover", context, capability="@agents.guide", topic=topic)
	if not topic:
		return text
	return "## " + next(part for part in text.split("\n## ") if part.startswith(f"{topic}\n"))


def _schema(required: list[str], **properties) -> dict:
	return {
		"type": "object",
		"properties": properties,
		"required": required,
		"additionalProperties": False,
	}


_ID = {"type": "string", "minLength": 1, "maxLength": 140}

# ``stream`` replaces ``handler`` for a client that accepts SSE. It returns an iterator of results.
TOOLS = {
	"huf_agent_list": {
		"handler": _tool("list", "agents:read", _agent_list),
		"description": "List the Huf agents you can run, with id, name and description.",
		"inputSchema": _schema([], query={"type": "string", "maxLength": 200}),
	},
	"huf_agent_run": {
		"handler": _tool("run", "agents:run", _agent_run),
		"stream": _tool("run", "agents:run", _agent_run_stream),
		"description": "Start a run of one Huf agent and get its run_id. The status is usually 'queued': read "
		"the answer with huf_run_get. Pass conversation_id to continue that conversation.",
		"inputSchema": _schema(
			["agent", "input"],
			agent={**_ID, "description": "agent id from huf_agent_list"},
			input={"type": "string", "minLength": 1, "maxLength": MAX_INPUT_CHARS},
			conversation_id={**_ID, "description": "from an earlier run with the same agent"},
		),
	},
	"huf_run_get": {
		"handler": _tool("run_get", "conversations:read", _run_get),
		"stream": _tool("run_get", "conversations:read", _run_get_stream),
		"description": "Get the status and output of a run you started. With wait_seconds it waits up to that "
		"long for the run to end.",
		"inputSchema": _schema(
			["run_id"],
			run_id=_ID,
			wait_seconds={"type": "integer", "minimum": 0, "maximum": MAX_WAIT},
		),
	},
	"huf_guide": {
		"handler": _tool("guide", "mcp:read", _guide),
		"description": "How to use the Huf agent tools: workflow, tools, limits and what 'queued' means.",
		"inputSchema": _schema([], topic={"type": "string", "enum": list(GUIDE_TOPICS)}),
	},
}
