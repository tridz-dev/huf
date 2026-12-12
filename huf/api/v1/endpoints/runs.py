"""Run endpoints for the Huf public developer API (v1).

Provides read access to Agent Run documents via the public v1 shape.
Ownership checks ensure callers can only access runs from conversations
they own, with the same no-existence-leak pattern as conversations.py.
"""

import base64
import json

import frappe

from huf.api.v1.context import RequestContext
from huf.api.v1.errors import ConflictError, NotFoundError, ValidationError
from huf.api.v1.scopes import require_agent_allowed, require_scope

MAX_PAGE_LENGTH = 100
DEFAULT_PAGE_LENGTH = 20
CANCELLED_MESSAGE = "Cancelled by user"  # == huf.ai.run_control.CANCELLED_BY_USER

# public status -> internal Agent Run status (cancelled is Failed + the cancel message)
_PUBLIC_TO_INTERNAL = {"queued": "Queued", "running": "Started", "completed": "Success", "failed": "Failed", "cancelled": "Failed"}


def _owns_run(run_doc, user: str) -> bool:
	"""Whether `user` is the owner of the run's conversation (or a System Manager).

	Agent Runs are owned via their parent conversation. Mirrors the ownership
	check in `_owns_conversation`, returning a bool instead of raising so
	callers can convert a failure into `NotFoundError` (no existence leak).
	"""
	if "System Manager" in frappe.get_roles():
		return True

	if not run_doc.conversation:
		return False

	conversation_doc = frappe.get_doc("Agent Conversation", run_doc.conversation)
	return conversation_doc.owner == user


def _to_public_shape(run_doc) -> dict:
	"""Build the public, stable shape for a single Agent Run.

	Maps the internal status to canonical public states:
	- Queued -> queued
	- Started -> running
	- Success -> completed
	- Failed -> failed

	Note: The doctype currently supports Queued/Started/Success/Failed.
	The public API defines requires_action and cancelled as possible future states,
	but they are not yet mapped from internal statuses.
	"""
	status_map = {
		"Queued": "queued",
		"Started": "running",
		"Success": "completed",
		"Failed": "failed",
	}

	internal_status = run_doc.status or ""
	canonical_status = status_map.get(internal_status, internal_status.lower())
	if internal_status == "Failed" and (getattr(run_doc, "error_message", None) or "") == CANCELLED_MESSAGE:
		canonical_status = "cancelled"

	return {
		"id": run_doc.name,
		"agent_id": run_doc.agent,
		"conversation_id": run_doc.conversation,
		"status": canonical_status,
		"output": run_doc.response,
		"created_at": str(run_doc.creation) if run_doc.creation else None,
	}


def _cancel_requested(run_id: str) -> bool:
	from huf.ai.run_control import is_run_cancelled

	return is_run_cancelled(run_id)


def _get_owned_run(context: RequestContext, run_id: str):
	"""Fetch an Agent Run the caller owns, or raise `NotFoundError` (no existence leak)."""
	if not frappe.db.exists("Agent Run", run_id):
		raise NotFoundError(f"Run '{run_id}' was not found.")
	run_doc = frappe.get_doc("Agent Run", run_id)
	if not _owns_run(run_doc, context.user):
		raise NotFoundError(f"Run '{run_id}' was not found.")
	return run_doc


def _encode_cursor(creation, name: str) -> str:
	return base64.urlsafe_b64encode(json.dumps([str(creation), name]).encode()).decode()


def _decode_cursor(cursor: str) -> tuple[str, str]:
	try:
		creation, name = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
		return str(creation), str(name)
	except Exception:
		raise ValidationError("Invalid cursor.")


def _parse_limit(raw) -> int:
	try:
		limit = int(raw or DEFAULT_PAGE_LENGTH)
	except (TypeError, ValueError):
		raise ValidationError("limit must be an integer.")
	return max(1, min(limit, MAX_PAGE_LENGTH))


def handle_list_runs(context: RequestContext) -> dict:
	"""GET /huf/api/v1/runs - the caller's runs, newest first.

	Query: `agent_id`, `status` (queued|running|completed|failed|cancelled),
	`since` (datetime, inclusive lower bound on creation), `limit`, `cursor`.
	Non-System-Manager callers only see runs of conversations they own.
	"""
	require_scope(context, "runs:read")
	form = frappe.local.form_dict

	agent_id = form.get("agent_id") or form.get("agent")
	if agent_id:
		require_agent_allowed(context, agent_id)

	run, conv = frappe.qb.DocType("Agent Run"), frappe.qb.DocType("Agent Conversation")
	query = (
		frappe.qb.from_(run)
		.left_join(conv)
		.on(run.conversation == conv.name)
		.select(run.name, run.agent, run.conversation, run.status, run.response, run.error_message, run.creation)
	)
	if "System Manager" not in frappe.get_roles(context.user):
		query = query.where(conv.owner == context.user)

	if agent_id:
		query = query.where(run.agent == agent_id)

	restriction = context.credential_agent_restriction
	if restriction and restriction.get("mode") == "selected":
		allowed = restriction.get("agents") or []
		if not allowed:
			return {"items": [], "limit": _parse_limit(form.get("limit")), "next_cursor": None}
		query = query.where(run.agent.isin(allowed))

	status = (form.get("status") or "").strip().lower()
	if status:
		if status not in _PUBLIC_TO_INTERNAL:
			raise ValidationError(f"Unsupported status '{status}'. Use one of: {', '.join(sorted(_PUBLIC_TO_INTERNAL))}.")
		query = query.where(run.status == _PUBLIC_TO_INTERNAL[status])
		if status == "cancelled":
			query = query.where(run.error_message == CANCELLED_MESSAGE)
		elif status == "failed":
			query = query.where((run.error_message.isnull()) | (run.error_message != CANCELLED_MESSAGE))

	since = form.get("since")
	if since:
		try:
			since_dt = frappe.utils.get_datetime(since)
		except Exception:
			raise ValidationError("since must be a valid datetime.")
		query = query.where(run.creation >= since_dt)

	if form.get("cursor"):
		c_creation, c_name = _decode_cursor(form["cursor"])
		query = query.where((run.creation < c_creation) | ((run.creation == c_creation) & (run.name < c_name)))

	limit = _parse_limit(form.get("limit"))
	rows = query.orderby(run.creation, order=frappe.qb.desc).orderby(run.name, order=frappe.qb.desc).limit(limit + 1).run(as_dict=True)

	has_more = len(rows) > limit
	rows = rows[:limit]
	items = [_to_public_shape(frappe._dict(r)) for r in rows]
	next_cursor = _encode_cursor(rows[-1]["creation"], rows[-1]["name"]) if has_more and rows else None
	return {"items": items, "limit": limit, "next_cursor": next_cursor}


def handle_cancel_run(context: RequestContext, run_id: str) -> dict:
	"""POST /huf/api/v1/runs/{run_id}/cancel - request cooperative cancellation.

	Idempotent: cancelling a terminal run returns 200 with its current state.
	A still-running run reports `cancel_requested: true` (cancellation is
	cooperative; the run loop stops at its next poll).
	"""
	require_scope(context, "runs:cancel")
	run_doc = _get_owned_run(context, run_id)
	require_agent_allowed(context, run_doc.agent)

	from huf.ai.run_control import cancel_agent_run

	try:
		result = cancel_agent_run(run_id)
	except frappe.PermissionError:
		raise NotFoundError(f"Run '{run_id}' was not found.")

	frappe.db.commit()  # make a finalised cancel visible before re-reading
	run_doc.reload()
	shape = _to_public_shape(run_doc)
	shape["cancel_requested"] = bool(result.get("cancel_requested"))
	if shape["cancel_requested"] and shape["status"] in ("queued", "running"):
		shape["status"] = "cancel_requested"
	return shape


def _raise_confirmation_error(exc) -> None:
	status = getattr(exc, "http_status_code", 400)
	message = str(exc) or getattr(exc, "code", "confirmation error")
	if status == 404:
		raise NotFoundError(message)
	if status in (409, 410):
		raise ConflictError(message)
	if status == 403:
		from huf.api.v1.errors import AuthorizationError

		raise AuthorizationError(message)
	raise ValidationError(message)


def _parse_decision(payload) -> bool | None:
	decision = payload.get("decision")
	if decision in (None, ""):
		return None
	decision = str(decision).strip().lower()
	if decision in ("approve", "approved", "yes", "true"):
		return True
	if decision in ("deny", "denied", "reject", "no", "false"):
		return False
	raise ValidationError("decision must be 'approve' or 'deny'.")


def _resume_agent_run(context: RequestContext, run_doc, payload) -> dict:
	from huf.ai import tool_confirmation as tc

	approve = _parse_decision(payload)
	if approve is None:
		raise ValidationError("decision ('approve' or 'deny') is required to resume an agent run.")

	approval_id = payload.get("approval_id")
	filters = {"agent_run": run_doc.name}
	if approval_id:
		filters["name"] = approval_id
	rows = frappe.get_all(
		"Agent Tool Confirmation", filters=filters, fields=["name", "state", "decision"], order_by="creation desc", limit=50
	)
	pending = [r for r in rows if r.state == "pending"]
	if not pending:
		# Idempotent replay of the same decision on an already-decided confirmation.
		wanted = "Approved" if approve else "Denied"
		if approval_id and rows and rows[0].state != "pending" and rows[0].decision == wanted:
			shape = _to_public_shape(run_doc)
			shape.update(approval_id=rows[0].name, approval_state=rows[0].state, resumed=False)
			return shape
		raise ConflictError(f"Run '{run_doc.name}' is not waiting for an approval.")
	target = pending[0].name
	if not approval_id and len(pending) > 1:
		raise ValidationError("Multiple approvals are pending; pass approval_id.")

	try:
		outcome = tc.decide(target, approve)
	except tc.ConfirmationError as exc:
		_raise_confirmation_error(exc)

	frappe.db.commit()
	run_doc.reload()
	shape = _to_public_shape(run_doc)
	shape.update(approval_id=target, approval_state=outcome["confirmation"]["state"], resumed=True)
	return shape


def _resume_flow_run(context: RequestContext, flow_run: str, payload) -> dict:
	from huf.ai.flow.api import resume_flow_run
	from huf.ai.flow.engine import FlowDefinitionGone

	if not frappe.has_permission("Agent Flow Run", "read", flow_run):
		raise NotFoundError(f"Run '{flow_run}' was not found.")
	status = frappe.db.get_value("Agent Flow Run", flow_run, "status")
	if not (status or "").startswith("Waiting"):
		raise ConflictError(f"Run '{flow_run}' is not waiting (status: {status}).")
	try:
		result = resume_flow_run(flow_run, payload.get("input"))
	except frappe.PermissionError:
		raise NotFoundError(f"Run '{flow_run}' was not found.")
	except FlowDefinitionGone as exc:
		raise ConflictError(str(exc))
	except frappe.ValidationError as exc:
		raise ValidationError(str(exc))
	return {"id": result["flow_run_id"], "kind": "flow", "status": (result.get("status") or "").lower(), "current_node_id": result.get("current_node_id"), "resumed": True}


def handle_resume_run(context: RequestContext, run_id: str) -> dict:
	"""POST /huf/api/v1/runs/{run_id}/resume - continue a run that is waiting.

	Agent runs: body `decision` (approve|deny) and optional `approval_id`
	approves or denies the run's pending tool confirmation. Flow runs
	(`Agent Flow Run` ids): optional `input` is merged into the flow context.
	"""
	require_scope(context, "agents:run")
	payload = frappe.local.form_dict

	if frappe.db.exists("Agent Run", run_id):
		run_doc = _get_owned_run(context, run_id)
		require_agent_allowed(context, run_doc.agent)
		return _with_idempotency(context, run_id, payload, lambda: _resume_agent_run(context, run_doc, payload))
	if frappe.db.exists("Agent Flow Run", run_id):
		return _with_idempotency(context, run_id, payload, lambda: _resume_flow_run(context, run_id, payload))
	raise NotFoundError(f"Run '{run_id}' was not found.")


IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60


def _idempotency_header() -> str | None:
	try:
		value = frappe.request.headers.get("Idempotency-Key") if frappe.request else None
	except Exception:
		return None
	value = (value or "").strip()
	return value[:200] or None


def _with_idempotency(context: RequestContext, run_id: str, payload, fn) -> dict:
	"""Replay the stored result when the same caller repeats an `Idempotency-Key` on a run (24h).

	Keys are scoped by user and run id; no header means no behaviour change.
	"""
	key = _idempotency_header()
	if not key:
		return fn()
	cache_key = f"huf_v1_resume_idem:{context.user}:{run_id}:{key}"
	cached = frappe.cache.get_value(cache_key)
	if cached is not None:
		return {**cached, "idempotent_replay": True}
	result = fn()
	frappe.cache.set_value(cache_key, result, expires_in_sec=IDEMPOTENCY_TTL_SECONDS)
	return result


def handle_get_run(context: RequestContext, run_id: str) -> dict:
	"""GET /huf/api/v1/runs/{run_id} - a single run the caller owns.

	The caller must own the run's parent conversation; otherwise `NotFoundError`
	is raised with no existence leak, same as `_get_owned_conversation`.
	"""
	require_scope(context, "conversations:read")

	if not frappe.db.exists("Agent Run", run_id):
		raise NotFoundError(f"Run '{run_id}' was not found.")

	run_doc = frappe.get_doc("Agent Run", run_id)

	if not _owns_run(run_doc, context.user):
		raise NotFoundError(f"Run '{run_id}' was not found.")

	return _to_public_shape(run_doc)
