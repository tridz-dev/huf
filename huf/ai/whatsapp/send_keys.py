# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Idempotent agent/tool WhatsApp sends (WP-9, A-001).

A send is identified by a key: the caller's explicit ``idempotency_key``, else a hash of the run, the
SDK tool call id (when there is one), the action and the payload. The first call claims the key in the
database (unique row, committed before anything is sent), sends, and stores the original result and
wamid. A repeat returns that result with ``deduplicated: true`` and sends nothing. A failed or refused
send releases its claim so a retry is evaluated afresh (policy such as STOP still applies to it). A claim
still ``Pending`` is an unfinished send of unknown outcome: the repeat is refused (``send_in_progress``)
rather than risk a second message. Keys expire after :data:`TTL_HOURS` (:data:`PENDING_TTL_MINUTES` for an
unfinished claim) and are purged daily.

Because the key includes the tool call id, two distinct tool calls with the same text are both sent.

A failure whose outcome is unknown (request timeout, connection reset, 5xx after the request left) keeps
its claim ``Pending``: Meta may have delivered it, so a retry must not send again. Only a definite
refusal (nothing reached Meta, or Meta rejected it with a 4xx) releases the claim.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable

import frappe
from frappe.utils import add_to_date, now_datetime

from huf.api import idempotency

DOCTYPE = "WhatsApp Send Key"
TTL_HOURS = 24
PENDING_TTL_MINUTES = 15
MAX_KEY_LENGTH = 200

# Run/identity plumbing that is not part of what the message says.
_NON_PAYLOAD = {
	"gateway_name", "agent_run", "agent_run_id", "conversation", "conversation_id", "agent_name",
	"call_id", "idempotency_key", "ignore_permissions",
}


class InvalidKey(ValueError):
	pass


def explicit_key(kwargs: dict) -> str:
	"""The caller's ``idempotency_key`` ('' when absent); raises :class:`InvalidKey` when unusable."""
	raw = kwargs.get("idempotency_key")
	if raw is None:
		return ""
	value = str(raw).strip()
	if len(value) > MAX_KEY_LENGTH:
		raise InvalidKey(f"idempotency_key must be at most {MAX_KEY_LENGTH} characters")
	return value


def derive_key(gateway: str, run_id: str | None, call_id: str | None, action: str, kwargs: dict, explicit: str = "") -> str:
	"""Stable key for one send. Scoped to the gateway; an explicit key is also scoped to run, action and recipient."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	payload = {k: v for k, v in kwargs.items() if k not in _NON_PAYLOAD}
	for field in ("to", "recipient", "phone_number"):
		if payload.get(field):
			payload[field] = bridge.normalize_phone(payload[field])
	if explicit:
		recipient = payload.get("to") or payload.get("recipient") or payload.get("phone_number") or ""
		material: Any = ["explicit", explicit, run_id or "", action, recipient]
	else:
		material = ["auto", run_id or "", call_id or "", action, payload]
	blob = json.dumps([gateway, material], sort_keys=True, default=str, ensure_ascii=False)
	return hashlib.sha256(blob.encode()).hexdigest()


def _claim(gateway: str, key: str, action: str = "", run: str = "", recipient: str = "", request_hash: str = "") -> bool:
	"""Insert the Pending claim and commit it. False when a live claim already exists."""
	_drop_if_expired(key)
	values = {
		"doctype": DOCTYPE, "key_hash": key, "gateway": gateway, "action": action, "status": "Pending",
		"agent_run": run or "", "recipient": recipient or "",
		"claimed_at": now_datetime(), "expires_at": add_to_date(now_datetime(), minutes=PENDING_TTL_MINUTES),
	}
	if request_hash:
		values["request_hash"] = request_hash
	solution = _run_solution(run)
	if solution:
		values["solution"] = solution
	try:
		frappe.get_doc(values).insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		return False
	frappe.db.commit()
	return True


def _run_solution(run: str) -> str | None:
	"""The solution the Agent Run belongs to (stamped on the claim so caps and usage can count by solution)."""
	if not run:
		return None
	try:
		return frappe.db.get_value("Agent Run", run, "solution") or None
	except Exception:
		return None


def _drop_if_expired(key: str) -> None:
	expires = frappe.db.get_value(DOCTYPE, key, "expires_at")
	if expires and expires < now_datetime():
		frappe.db.delete(DOCTYPE, {"name": key})


def _release(key: str) -> None:
	frappe.db.delete(DOCTYPE, {"name": key})
	frappe.db.commit()


# Pre-send refusal codes that never reach Meta.
_NO_SEND_GRAPH_CODES = {1, 2}  # Graph "unknown error" / "service temporarily unavailable": outcome unknown


def is_definite_failure(result: Any) -> bool:
	"""True when a failed send certainly did not deliver (safe to release the claim and retry).

	Anything ambiguous (free-text errors, a transport failure, a retryable or 5xx Graph error) is unknown.
	"""
	if not isinstance(result, dict) or result.get("success"):
		return False
	if result.get("definite") is True:
		return True
	error = result.get("error")
	if not isinstance(error, str) or not error:
		return False
	if error == "send_failed":
		code = result.get("graph_code")
		return code is not None and code not in _NO_SEND_GRAPH_CODES and not result.get("retryable")
	return error.replace("_", "").isalnum() and error == error.lower()  # a policy / validation code, not free text


def _message_id(result: dict) -> str:
	data = result.get("data") if isinstance(result.get("data"), dict) else result
	return str((data or {}).get("message_id") or "")


def _finish(key: str, raw: str, result: dict) -> None:
	frappe.db.set_value(DOCTYPE, key, {
		"status": "Sent", "result": raw, "message_id": _message_id(result),
		"expires_at": add_to_date(now_datetime(), hours=TTL_HOURS),
	}, update_modified=False)
	frappe.db.commit()


def run_once(
	gateway: str, key: str, action: str, send: Callable[[], str], run: str = "", recipient: str = ""
) -> str:
	"""Run ``send`` (returns the tool's JSON) at most once per ``key``."""
	try:
		claimed = _claim(gateway, key, action, run, recipient)
	except Exception:
		try:
			frappe.log_error(title="WhatsApp send key claim failed")
		except Exception:
			pass
		return json.dumps({  # fail closed: an unrecorded send could not be capped or deduplicated
			"success": False, "error": "send_unavailable", "definite": True,
			"message": "The send could not be recorded, so it was not sent.",
		})
	if not claimed:
		row = frappe.db.get_value(DOCTYPE, key, ["status", "result"], as_dict=True)
		if row and row.status == "Sent" and row.result:
			original = json.loads(row.result)
			original["deduplicated"] = True
			if isinstance(original.get("data"), dict):
				original["data"]["deduplicated"] = True
			return json.dumps(original, default=str)
		return json.dumps({
			"success": False, "error": "send_in_progress",
			"message": "An identical send is already in progress or its outcome is unknown; it was not sent again.",
		})
	try:
		raw = send()
	except frappe.PermissionError:
		_release(key)
		raise
	try:
		result = json.loads(raw)
	except ValueError:
		result = {}
	if isinstance(result, dict) and result.get("success"):
		_finish(key, raw, result)
	elif is_definite_failure(result):
		_release(key)
	return raw


# Result statuses of the channel reply API that mean nothing was sent.
_NOT_SENT_STATUSES = {"refused", "error", "needs_template"}


def run_once_rest(
	gateway: str, key: str, action: str, send: Callable[[], dict], request_hash: str, recipient: str = ""
) -> dict:
	"""Run a REST send (``send`` returns the method's result dict) at most once per ``key``.

	The same durable claim as :func:`run_once`, so a REST send and an agent-tool send share one table. A repeat
	with the same ``request_hash`` returns the original result with ``idempotent_replay: true`` and sends
	nothing; a repeat with a different body raises ``IdempotencyConflictError``. A claim still pending means the
	outcome is unknown, so the repeat is refused rather than risk a second message.
	"""
	try:
		claimed = _claim(gateway, key, action, "", recipient, request_hash)
	except Exception:
		try:
			frappe.log_error(title="WhatsApp send key claim failed")
		except Exception:
			pass
		return {  # fail closed: an unrecorded send could not be deduplicated
			"success": False, "error": "send_unavailable", "definite": True,
			"message": "The send could not be recorded, so it was not sent.",
		}
	if not claimed:
		row = frappe.db.get_value(DOCTYPE, key, ["status", "result", "request_hash"], as_dict=True)
		if row and row.request_hash and row.request_hash != request_hash:
			raise idempotency.IdempotencyConflictError()
		if row and row.status == "Sent" and row.result:
			return {**json.loads(row.result), "idempotent_replay": True, "deduplicated": True}
		return {
			"success": False, "error": "send_in_progress",
			"message": "An identical send is already in progress or its outcome is unknown; it was not sent again.",
		}
	try:
		result = send()
	except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
		_release(key)  # refused before anything reached Meta
		raise
	if isinstance(result, dict) and (result.get("success") or result.get("status") == "sent"):
		_finish(key, json.dumps(result, default=str), result)
	elif isinstance(result, dict) and (result.get("status") in _NOT_SENT_STATUSES or is_definite_failure(result)):
		_release(key)
	return result


def _rest_store(claim: str, route: str, kwargs: dict, request_hash: str, send: Callable[[], dict]) -> dict:
	gateway = str(kwargs.get("gateway_name") or kwargs.get("gateway") or "")
	return run_once_rest(gateway, claim, route.rsplit(".", 1)[-1], send, request_hash, str(kwargs.get("to") or ""))


# Decorator for a REST send: honours Idempotency-Key with a durable claim (see huf.api.idempotency).
idempotent_send = idempotency.idempotent(store=_rest_store)


def purge_expired() -> None:
	frappe.db.delete(DOCTYPE, {"expires_at": ("<", now_datetime())})
