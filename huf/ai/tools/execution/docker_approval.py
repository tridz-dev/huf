"""Human approval for the docker tool's destructive and host-touching actions.

``confirm_destructive`` is a model-supplied boolean, so on its own it confirms nothing. Actions that stop
or remove containers, tear down a compose project, start a container with mounts, a network, published ports
or a user override, run an exec that is privileged or has no explicit non-root user, or bring up a compose file with such options are
parked behind an ``Agent Execution Approval`` (kind ``docker_exec``), the way SSH commands are. The resumable
payload is held in the cache only (the audit rows carry a digest), and the approved
job re-runs the full docker policy as the original requester. Read-only actions never come here.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
from typing import Any

import frappe
from frappe.utils import add_to_date, now_datetime

from huf.ai.runtime.queues import enqueue_job

KIND = "docker_exec"
CAPABILITY = "docker.run"
APPROVAL_TTL_HOURS = 24
_PREFIX = "huf_pending_docker_execution"
_JOB = "huf.ai.tools.execution.docker_approval.execute_job"

APPROVAL_ACTIONS = frozenset({"stop_container", "restart_container", "remove_container", "compose_down"})
# run_container options that reach beyond the container: bind/volume mounts, networks, a user override,
# host port publishing
_RUN_OPTIONS = ("volumes", "network", "user", "ports")
# compose service keys with the same reach (the rendered config of a compose_up is inspected)
_COMPOSE_SERVICE_OPTIONS = ("volumes", "network_mode", "user", "ports", "privileged")

# Set only by ``execute_job`` (never by a model-supplied argument) while an approved action runs.
_approved: contextvars.ContextVar[bool] = contextvars.ContextVar("huf_docker_approved", default=False)


class PendingExecutionExpired(Exception):
	"""The cached hold for a parked docker action expired before approval."""


@contextlib.contextmanager
def approved_execution():
	token = _approved.set(True)
	try:
		yield
	finally:
		_approved.reset(token)


def is_approved() -> bool:
	return _approved.get()


def _compose_is_sensitive(config) -> bool:
	services = config.get("services") if isinstance(config, dict) else None
	if not isinstance(services, dict):
		return True  # fail closed: a config we cannot read is not known to be harmless
	return any(not isinstance(svc, dict) or any(svc.get(opt) for opt in _COMPOSE_SERVICE_OPTIONS)
		for svc in services.values())


def needs_approval(action: str | None, kwargs: dict, compose_config: dict | None = None) -> bool:
	"""``compose_config`` is the rendered ``docker compose config`` of a compose_up. ``start_container`` only
	starts an existing container with its existing settings, so it stays ungated."""
	if action in APPROVAL_ACTIONS:
		return True
	if action == "run_container":
		return any(kwargs.get(option) for option in _RUN_OPTIONS)
	if action == "exec_container":
		# Only an explicit non-root user narrows privileges. No user means the image default (often root), so
		# it is gated like root/uid 0; root itself is hard-blocked earlier by reject_exec_args.
		user = str(kwargs.get("user") or "").strip().split(":")[0].lower()
		if kwargs.get("privileged") or not user or user == "root":
			return True
		return user.isdigit() and int(user) == 0
	if action == "compose_up":
		return _compose_is_sensitive(compose_config)
	return False


def _digest(action: str, kwargs: dict) -> str:
	body = json.dumps({"action": action, "kwargs": kwargs}, sort_keys=True, default=str)
	return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _key(approval_name: str) -> str:
	return f"{_PREFIX}:{approval_name}"


def _clean(kwargs: dict) -> dict:
	"""JSON-safe copy of the model's arguments (the injected agent context is not one of them)."""
	return json.loads(json.dumps({k: v for k, v in kwargs.items() if k != "agent_doc"}, default=str))


def park(action: str, kwargs: dict, agent_doc: Any) -> dict:
	"""Create the audit row and the pending approval, hold the payload, and tell the model it is waiting."""
	if agent_doc is None:
		return {"success": False, "error": "Rejected by isolation policy: approval requires an agent context"}
	acting_user = frappe.session.user
	agent_name = getattr(agent_doc, "name", None) or str(agent_doc)
	payload_kwargs = _clean(kwargs)
	ref = _digest(action, payload_kwargs)
	call = frappe.get_doc(
		{
			"doctype": "Agent Tool Call",
			"tool": "docker_execution",
			"is_mcp_tool": 0,
			"tool_args": json.dumps({"action": action, "payload_ref": ref}),
			"status": "Started",
			"execution_kind": KIND,
			"code_ref": ref,
		}
	)
	call.insert(ignore_permissions=True)
	approval = frappe.get_doc(
		{
			"doctype": "Agent Execution Approval",
			"agent_tool_call": call.name,
			"execution_kind": KIND,
			"requested_capability": CAPABILITY,
			"code_ref": ref,
			"status": "Pending",
			"requested_by": acting_user,
			"expires_on": add_to_date(now_datetime(), hours=APPROVAL_TTL_HOURS),
		}
	)
	original_user = frappe.session.user
	try:
		frappe.set_user("Administrator")
		approval.insert(ignore_permissions=True)
	finally:
		frappe.set_user(original_user)
	frappe.cache().set_value(
		_key(approval.name),
		json.dumps({"action": action, "kwargs": payload_kwargs, "acting_user": acting_user, "agent_name": agent_name}),
		expires_in_sec=APPROVAL_TTL_HOURS * 3600,
	)
	call.status = "Queued"
	call.save(ignore_permissions=True)
	return {
		"success": True,
		"status": "Pending Approval",
		"agent_tool_call": call.name,
		"approval": approval.name,
		"message": f"Docker action '{action}' paused pending human approval.",
	}


def load_pending_execution(approval_doc) -> dict:
	raw = frappe.cache().get_value(_key(approval_doc.name))
	payload = None
	if raw:
		try:
			payload = json.loads(raw)
		except (TypeError, ValueError):
			payload = None
	if not isinstance(payload, dict):
		frappe.log_error(
			title="Huf Docker Execution Approval",
			message=f"pending docker execution hold for approval {approval_doc.name} is missing or corrupt",
		)
		raise PendingExecutionExpired(approval_doc.name)
	action, kwargs = payload.get("action"), payload.get("kwargs")
	if not isinstance(action, str) or not isinstance(kwargs, dict) or _digest(action, kwargs) != (approval_doc.code_ref or ""):
		frappe.throw("The parked docker execution failed its integrity check; refusing to enqueue.", frappe.ValidationError)
	for field in ("acting_user", "agent_name"):
		if not isinstance(payload.get(field), str) or not payload[field]:
			frappe.throw(
				f"The parked docker execution has no {field.replace('_', ' ')}; refusing to enqueue.",
				frappe.ValidationError,
			)
	return {"action": action, "kwargs": kwargs, "acting_user": payload["acting_user"], "agent_name": payload["agent_name"]}


def clear_pending_execution(approval_name: str) -> None:
	frappe.cache().delete_key(_key(approval_name))


def enqueue_approved_execution(approval_doc, payload: dict) -> None:
	enqueue_job(
		"code_execution",
		_JOB,
		timeout=360,
		agent_tool_call_name=approval_doc.agent_tool_call,
		action=payload["action"],
		kwargs=payload["kwargs"],
		acting_user=payload["acting_user"],
		agent_name=payload["agent_name"],
		now=bool(getattr(frappe.flags, "in_test", False)),
	)
	clear_pending_execution(approval_doc.name)


def execute_job(agent_tool_call_name: str, action: str, kwargs: dict, acting_user: str, agent_name: str) -> None:
	"""Run an approved docker action as the original requester, through the full docker policy."""
	from huf.ai.tools import docker_execution

	call = frappe.get_doc("Agent Tool Call", agent_tool_call_name)
	call.status = "Started"
	call.save(ignore_permissions=True)
	original_user = frappe.session.user
	try:
		frappe.set_user(acting_user)
		agent = frappe.get_doc("Agent", agent_name)
		with approved_execution():
			result = docker_execution.handle_action(**{**kwargs, "action": action, "agent_doc": agent})
		ok = bool(result.get("success"))
		call.status = "Completed" if ok else "Failed"
		call.exit_status = "Ok" if ok else "Error"
		call.tool_result = result
		call.error_message = None if ok else str(result.get("error") or "Docker action failed")[:60000]
	except Exception as exc:  # noqa: BLE001
		call.status = "Failed"
		call.exit_status = "Error"
		call.error_message = f"{type(exc).__name__}: {exc}"[:60000]
		frappe.log_error(title="Huf Docker Execution", message=f"execute_job failed for {agent_tool_call_name}: {exc}")
	finally:
		frappe.set_user(original_user)
	call.save(ignore_permissions=True)
