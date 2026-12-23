# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt
# ruff: noqa: TRY003

"""Invoke one published capability for an authenticated MCP caller (T07-PR11).

Order on every call: feature flag -> capability enabled and visible to this client, user and
role -> target permission as the caller -> credential scope -> reserved arguments stripped ->
JSON-Schema validation -> rate limit -> idempotency replay -> approval -> execute through the
existing runner -> output shaped by the output schema -> audit.

Approvals reuse ``Agent Tool Confirmation`` (``huf.ai.tool_confirmation``): the request is
parked bound to an HMAC of the exact arguments, expires after 15 minutes, can be decided only
by the requesting user from an interactive Huf session (never by an MCP tool), and is consumed
once by a later invoke that passes ``approval_id`` with the same arguments.
"""

from __future__ import annotations

import hashlib
import hmac
import json

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from huf.ai.external import audit
from huf.ai.external.capabilities import (
	CapabilityError,
	caller_client,
	load_for_caller,
	strip_reserved,
	validate_args,
)
from huf.ai.external.limits import enforce_capability_quota
from huf.ai.external.shaping import shape_output
from huf.ai.external.targets import RUN_SCOPES, execute

APPROVAL_TOOL_PREFIX = "mcp_capability:"
APPROVED_USE_WINDOW_MINUTES = 30
IDEMPOTENCY_TTL_SECONDS = 24 * 3600
MAX_IDEMPOTENCY_KEY_LEN = 128
_EXECUTING = "__executing__"
_IN_PROGRESS = "__in_progress__"


def approval_tool_name(capability_key: str) -> str:
	return f"{APPROVAL_TOOL_PREFIX}{capability_key}"


def is_capability_approval(tool: str | None) -> bool:
	return str(tool or "").startswith(APPROVAL_TOOL_PREFIX)


def _bound_args(doc, args: dict, context) -> dict:
	"""What an approval is bound to: capability, schema version, the target it points at, the
	client credential that asked, and the exact arguments. Repointing the capability, or using
	another key/token of the same user, therefore never matches an earlier approval."""
	client = caller_client(context)
	return {
		"capability": doc.capability_key,
		"schema_version": doc.schema_version,
		"target": [doc.target_type, doc.target_name],
		"client": list(client) if client else None,
		"credential": getattr(context, "credential_id", None),
		"arguments": args,
	}


# ------------------------------------------------------------------ scope
def require_run_scope(doc, context) -> None:
	scope = RUN_SCOPES.get(doc.target_type)
	scopes = context.credential_scopes
	if scopes is not None and (scope not in scopes or "mcp:read" not in scopes):
		raise CapabilityError("scope_missing", f"This credential lacks the 'mcp:read' and '{scope}' scopes.")


# ------------------------------------------------------------------ idempotency
def _idem_key(context, doc, key: str) -> str:
	digest = hashlib.sha256(
		f"{context.user}|{context.credential_id}|{doc.capability_key}|{key}".encode()
	).hexdigest()
	return frappe.cache.make_key(f"huf:mcp-cap:idem:{digest}")


def _args_digest(args: dict) -> str:
	from huf.ai.tool_confirmation.hashing import args_hash

	return args_hash(args)


def _idem_get(slot: str) -> dict | None:
	raw = frappe.cache.get(slot)
	if not raw:
		return None
	try:
		return json.loads(raw)
	except ValueError:
		return None


def _idem_put(slot: str, value: dict, *, only_new: bool = False) -> bool:
	return bool(
		frappe.cache.set(slot, json.dumps(value, default=str), ex=IDEMPOTENCY_TTL_SECONDS, nx=only_new)
	)


# ------------------------------------------------------------------ approvals
def _park(doc, bound: dict) -> dict:
	from huf.ai.external.approval_card import notify_owner
	from huf.ai.tool_confirmation import park

	request = park(approval_tool_name(doc.capability_key), bound)
	notify_owner(request, frappe.session.user)
	return request


def _consume_approval(doc, bound: dict, approval_id: str, context) -> None:
	"""Claim an approved confirmation for exactly these arguments (single use)."""
	from huf.ai.tool_confirmation import DOCTYPE
	from huf.ai.tool_confirmation.hashing import args_hash

	row = frappe.db.get_value(
		DOCTYPE,
		str(approval_id or ""),
		["name", "user", "tool", "state", "args_hash", "result", "decided_at", "expires_at"],
		as_dict=True,
	)
	if not row or row.user != context.user or row.tool != approval_tool_name(doc.capability_key):
		raise CapabilityError("approval_not_found", "Approval was not found.")
	if row.state == "pending":
		if get_datetime(row.expires_at) <= now_datetime():
			raise CapabilityError(
				"approval_expired", "The approval request expired. Invoke again to request a new one."
			)
		raise CapabilityError("approval_pending", "The approval has not been decided yet. Approve it in Huf.")
	if row.state != "approved" or row.result:
		raise CapabilityError(
			"approval_not_usable", f"The approval is {row.state if not row.result else 'already used'}."
		)
	if (
		not row.decided_at
		or add_to_date(get_datetime(row.decided_at), minutes=APPROVED_USE_WINDOW_MINUTES) <= now_datetime()
	):
		raise CapabilityError(
			"approval_expired", "The approval was not used in time. Invoke again to request a new one."
		)
	if not hmac.compare_digest(args_hash(bound), str(row.args_hash or "")):
		raise CapabilityError(
			"approval_args_mismatch",
			"The arguments, target or credential differ from the approved request.",
		)
	# Lock the row so two concurrent invokes cannot both claim it; the loser sees result set.
	locked = frappe.db.get_value(DOCTYPE, row.name, ["state", "result"], as_dict=True, for_update=True)
	if not locked or locked.state != "approved" or locked.result:
		raise CapabilityError("approval_not_usable", "The approval is already used.")
	frappe.db.set_value(DOCTYPE, row.name, "result", _EXECUTING, update_modified=False)


def _close_approval(approval_id: str, ok: bool, output, error: str | None) -> None:
	from huf.ai.tool_confirmation import DOCTYPE, _redact

	frappe.db.set_value(
		DOCTYPE,
		approval_id,
		{
			"state": "executed" if ok else "failed",
			"raw_args": "",
			"result": json.dumps(_redact(output), default=str)[:10000] if ok else "",
			"error": (error or "")[:500] if not ok else None,
		},
		update_modified=False,
	)


def recheck_for_decision(confirmation, user: str) -> None:
	"""Called by ``tool_confirmation.decide`` before an approve: the capability must still be
	published, enabled and readable by the requester. Raises ``PermissionError`` otherwise."""
	if user != confirmation.user:
		raise frappe.PermissionError("only the requesting user may decide")
	key = str(confirmation.tool)[len(APPROVAL_TOOL_PREFIX) :]
	if key.startswith("@"):  # reserved names are not published capabilities
		from huf.ai.external.pages import publish

		if key != publish.KEY:
			raise frappe.PermissionError("unknown approval kind")
		publish.recheck(confirmation, user)
		return
	name = frappe.db.get_value("MCP Published Capability", {"capability_key": key}, "name")
	if not name:
		raise frappe.PermissionError("capability no longer published")
	cap = frappe.get_doc("MCP Published Capability", name)
	from huf.ai.external.capabilities import _schema_current, _target_readable

	if not cap.enabled or not _schema_current(cap) or not _target_readable(cap):
		raise frappe.PermissionError("capability no longer available to this user")
	try:
		bound = json.loads(confirmation.raw_args or "{}")
	except ValueError:
		bound = {}
	if bound.get("target") != [cap.target_type, cap.target_name]:
		raise frappe.PermissionError("capability target changed since the request")


# ------------------------------------------------------------------ invoke
def _response(doc, status: str, **extra) -> dict:
	return {"capability": doc.capability_key, "status": status, **extra}


def invoke(context, capability: str, arguments=None, *, approval_id=None, idempotency_key=None) -> dict:
	"""Run one capability for ``context.user``. Raises ``CapabilityError`` on refusal."""
	try:
		doc = load_for_caller(capability, context)
		require_run_scope(doc, context)
		args, stripped = strip_reserved(arguments)
		validate_args(doc, args)
		enforce_capability_quota(doc, context.user)
	except CapabilityError as err:
		audit.emit(
			"deny",
			context,
			capability=str(capability)[:140],
			code=err.code,
			reason=getattr(err, "reason", None),
		)
		raise

	bound = _bound_args(doc, args, context)
	digest = _args_digest(bound)
	meta = {"stripped_arguments": stripped} if stripped else {}
	slot = None
	if idempotency_key:
		key = str(idempotency_key)[:MAX_IDEMPOTENCY_KEY_LEN]
		slot = _idem_key(context, doc, key)
		seen = _idem_get(slot)
		if seen and seen.get("args_hash") != digest:
			raise CapabilityError(
				"idempotency_conflict", "This idempotency key was used with different arguments."
			)
		if seen and seen.get("response"):
			audit.emit("replay", context, capability=doc.capability_key, args_hash=digest)
			return {**seen["response"], "idempotent_replay": True}
		if seen and seen.get("approval_id") and not approval_id:
			approval_id_pending = seen["approval_id"]
			return _response(
				doc, "approval_required", approval_id=approval_id_pending, idempotent_replay=True, **meta
			)
		if seen and seen.get("state") == _IN_PROGRESS:
			raise CapabilityError(
				"idempotency_in_progress", "A call with this idempotency key is still running."
			)

	if doc.requires_approval != "Never" and not approval_id:
		request = _park(doc, bound)
		if slot:
			_idem_put(slot, {"args_hash": digest, "approval_id": request["id"]})
		audit.emit(
			"approval_requested",
			context,
			capability=doc.capability_key,
			approval=request["id"],
			args_hash=digest,
		)
		return _response(
			doc,
			"approval_required",
			approval_id=request["id"],
			expires_at=request.get("expires_at"),
			message="Approve this request in Huf (Approvals), then call huf_invoke again with the same "
			"arguments and this approval_id.",
			**meta,
		)

	if doc.requires_approval != "Never":
		try:
			_consume_approval(doc, bound, approval_id, context)
		except CapabilityError as err:
			audit.emit(
				"approval_rejected",
				context,
				capability=doc.capability_key,
				code=err.code,
				approval=str(approval_id)[:64],
			)
			raise
	elif approval_id:
		raise CapabilityError("approval_not_found", "This capability does not use approvals.")

	if slot and not _idem_put(slot, {"args_hash": digest, "state": _IN_PROGRESS}, only_new=True):
		if not approval_id:
			raise CapabilityError(
				"idempotency_in_progress", "A call with this idempotency key is still running."
			)
		_idem_put(slot, {"args_hash": digest, "state": _IN_PROGRESS})

	audit.emit("invoke", context, capability=doc.capability_key, args_hash=digest, approval=approval_id)
	try:
		result = shape_output(doc, execute(doc, args, context))
	except Exception as exc:
		if slot:
			frappe.cache.delete(slot)
		if approval_id:
			_close_approval(approval_id, False, None, getattr(exc, "code", None) or type(exc).__name__)
		audit.emit(
			"failed", context, capability=doc.capability_key, error=getattr(exc, "code", type(exc).__name__)
		)
		if isinstance(exc, CapabilityError):
			raise
		if isinstance(exc, frappe.PermissionError):
			raise CapabilityError(
				"permission_denied", "You do not have permission to run this capability."
			) from None
		frappe.log_error(title="mcp capability invoke failed")
		raise CapabilityError("execution_failed", "The capability failed to run.") from None

	if approval_id:
		_close_approval(approval_id, True, result, None)
	response = _response(
		doc, "completed", result=result, **({"approval_id": approval_id} if approval_id else {}), **meta
	)
	if slot:
		_idem_put(slot, {"args_hash": digest, "response": response})
	audit.emit("executed", context, capability=doc.capability_key, args_hash=digest)
	return response
