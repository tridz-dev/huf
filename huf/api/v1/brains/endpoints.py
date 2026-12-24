"""Connector endpoints: a user's computer claims that user's queued turns and returns the answers."""

from __future__ import annotations

import frappe

from huf.ai.subscription.brain import broker
from huf.api.v1.context import RequestContext
from huf.api.v1.errors import (
	AuthorizationError,
	ConflictError,
	NotFoundError,
	PayloadTooLargeError,
	ValidationError,
)
from huf.api.v1.scopes import require_scope

SCOPE = "brains:connect"
SUPPORTED_BRAINS = ("claude",)
SUBSCRIPTION_AUTH_METHOD = "claude.ai"
MAX_RESULT_CHARS = 1_000_000
MAX_ERROR_CHARS = 2000


def _connector_user(context: RequestContext) -> str:
	"""Only a credential that was explicitly granted the connector scope may act as a connector."""
	require_scope(context, SCOPE)
	if context.credential_scopes is None or not context.user or context.user == "Guest":
		raise AuthorizationError(f"A connector needs an API key with the '{SCOPE}' scope.")
	restriction = context.credential_agent_restriction
	if restriction and restriction.get("mode") == "selected":
		raise AuthorizationError("An API key limited to selected agents cannot run a connector.")
	return context.user


def _text_arg(name: str, required: bool = True, limit: int = 200) -> str | None:
	value = frappe.local.form_dict.get(name)
	if value in (None, ""):
		if required:
			raise ValidationError(f"{name} is required.")
		return None
	if not isinstance(value, str):
		raise ValidationError(f"{name} must be a string.")
	return value[:limit]


def _require_online(user: str, connector_id: str) -> None:
	state = broker.touch(user, connector_id)
	if state != broker.ONLINE:
		raise ConflictError(f"This connector is no longer active ({state}).", details={"reason": state})


def handle_connect(context: RequestContext) -> dict:
	"""POST /brains/connect - become the caller's active connector."""
	user = _connector_user(context)
	brain = _text_arg("brain")
	if brain not in SUPPORTED_BRAINS:
		raise ValidationError(f"Unsupported brain '{brain}'. Use one of: {', '.join(SUPPORTED_BRAINS)}.")
	if _text_arg("auth_method") != SUBSCRIPTION_AUTH_METHOD:
		raise ValidationError("The local Claude must be signed in with a Claude subscription, not an API key.")
	connector_id = broker.connect(
		user,
		{
			"brain": brain,
			"label": _text_arg("label", required=False, limit=100),
			"cli_version": _text_arg("cli_version", required=False, limit=50),
			"connector_version": _text_arg("connector_version", required=False, limit=50),
			"auth_method": SUBSCRIPTION_AUTH_METHOD,
		},
	)
	return {"connector_id": connector_id, "user": user, "max_wait_seconds": broker.MAX_CLAIM_WAIT_SECONDS}


def handle_status(context: RequestContext) -> dict:
	"""GET /brains - the caller's own connector."""
	record = broker.presence(_connector_user(context))
	if not record or record.get("state") != broker.ONLINE:
		return {"online": False}
	shown = ("brain", "label", "cli_version", "connector_version", "auth_method", "connected_at")
	return {"online": True, **{k: record.get(k) for k in shown}}


def handle_claim(context: RequestContext) -> dict:
	"""POST /brains/claim - take the caller's next queued turn, waiting briefly for one."""
	user = _connector_user(context)
	connector_id = _text_arg("connector_id")
	try:
		wait = float(frappe.local.form_dict.get("wait") or 0)
	except (TypeError, ValueError):
		raise ValidationError("wait must be a number of seconds.")
	_require_online(user, connector_id)
	# Checking the API key updated its row; waiting with that row locked would block the key's other requests.
	frappe.db.commit()  # nosemgrep: justified, release the key row before waiting
	turn = broker.claim(user, connector_id, wait)
	if turn is None:
		_require_online(user, connector_id)
	return {"turn": turn}


def handle_heartbeat(context: RequestContext, turn_id: str) -> dict:
	"""POST /brains/turns/{turn_id}/heartbeat - still working; tells the connector if it should stop."""
	user = _connector_user(context)
	state = broker.beat(user, turn_id, _text_arg("claim"))
	if state is None:
		raise NotFoundError(f"Turn '{turn_id}' was not found.")
	broker.touch(user, _text_arg("connector_id"))
	return {"state": state}


def handle_result(context: RequestContext, turn_id: str) -> dict:
	"""POST /brains/turns/{turn_id}/result - store the answer once; repeats and late results change nothing."""
	user = _connector_user(context)
	payload = frappe.local.form_dict
	status = _text_arg("status")
	if status not in ("success", "error"):
		raise ValidationError("status must be 'success' or 'error'.")
	text = payload.get("text") or ""
	if not isinstance(text, str):
		raise ValidationError("text must be a string.")
	if len(text) > MAX_RESULT_CHARS:
		raise PayloadTooLargeError("The answer is too long.")
	usage = payload.get("usage")
	result = {
		"status": status,
		"text": text,
		"usage": usage if isinstance(usage, dict) else {},
		"error_code": _text_arg("error_code", required=False, limit=100),
		"error": _text_arg("error", required=False, limit=MAX_ERROR_CHARS),
	}
	outcome = broker.finish(user, turn_id, _text_arg("claim"), result)
	if outcome == "unknown":
		raise NotFoundError(f"Turn '{turn_id}' was not found.")
	return {"outcome": outcome}


def handle_disconnect(context: RequestContext) -> dict:
	"""POST /brains/disconnect - stop the caller's connector."""
	user = _connector_user(context)
	return {"disconnected": broker.disconnect(user, _text_arg("connector_id", required=False))}
