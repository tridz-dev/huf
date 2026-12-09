# Copyright (c) 2026, Huf and Contributors
# For license information, please see license.txt

"""HTTP route firing an Automation Trigger of type "Webhook".

Net-new runtime: a grep across the whole ``huf/`` tree found no live HTTP
route resolving the legacy "Agent Trigger" doctype's Webhook type either --
``webhook_slug`` was schema-only before this file. There is therefore no
legacy behavior to preserve or fall back to; the
``automation_trigger_runtime`` flag (see ``automation/runtime_flag.py``)
being ``"legacy"`` just means this endpoint is disabled.

Follows the same allow_guest whitelisted-webhook convention already used by
``huf.ai.gateway_webhook.handle_gateway_webhook``: the routing key (here,
the Automation Trigger's ``webhook_slug``) is read directly off the query
string via ``frappe.request.args`` rather than taken as a function kwarg,
because ``frappe.app.make_form_dict`` replaces ``frappe.form_dict`` wholesale
with the parsed JSON body whenever ``Content-Type`` is ``application/json``
-- every real webhook caller posts JSON, so a query-string kwarg named
``slug`` would never actually reach this function on a live call. The
response shape (``{"success": bool, "error": str}`` on failure) also mirrors
``gateway_webhook.py``.

Trigger settings honoured here: ``allowed_methods`` (blank keeps the legacy
GET/POST pair), ``auth_mode`` (blank keeps the legacy ``X-Webhook-Key`` header;
``None``, ``Bearer Token``, ``Basic Auth`` and ``Signature`` are the other
modes (Bearer and Basic read ``X-Webhook-Authorization``, falling back to ``Authorization``), all checked against the trigger's ``webhook_key`` secret) and
``response_mode`` (``Sync`` runs the agent in the request and returns its
answer; blank or ``Async`` keeps the queue-first behaviour). ``payload_mapping``
is still out of scope. Credentials travel in headers, never the query string or
body, so the secret never lands in access logs or inside the
``trigger_context`` payload handed to the automation.

Routing safety: the URL's ``slug`` is the *only* input that selects which
Automation Trigger (and therefore which Automation) runs. The request body
is parsed only after routing + auth have both succeeded, and is passed to
``run_automation`` purely as inert ``trigger_context`` data -- nothing in
the payload is ever read to choose a doctype, trigger, or automation name.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import frappe
from frappe import _

# Headers never forwarded into trigger_context: credentials that must not be
# echoed back into automation prompts, logs, or (eventually) chat history.
_EXCLUDED_HEADERS = frozenset({"authorization", "cookie", "x-webhook-key", "x-webhook-authorization"})

# Blank ``allowed_methods`` keeps the behaviour the endpoint had before the field was honoured.
_DEFAULT_METHODS = ("GET", "POST")
_ALL_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_DEFAULT_SIGNATURE_HEADER = "X-Signature-256"

# Generic messages for the two failure modes that must not leak details:
# unknown/disabled/wrong-type slugs, and slugs that resolve but whose key
# check fails. Neither message names the automation, the trigger, or why a
# slug didn't resolve (unknown vs. disabled vs. wrong trigger_type all look
# identical from the outside).
_NOT_FOUND = {"success": False, "error": "Not found."}
_INVALID_KEY = {"success": False, "error": "Invalid webhook key."}
_METHOD_NOT_ALLOWED = {"success": False, "error": "Method not allowed."}


@frappe.whitelist(allow_guest=True, methods=list(_ALL_METHODS))
def handle_automation_webhook():
	"""Resolve `?slug=...` to an Automation Trigger and run its Automation."""
	from huf.ai.automation.runner import run_automation
	from huf.ai.automation.runtime_flag import automation_runtime_is_new

	if not automation_runtime_is_new():
		frappe.local.response["http_status_code"] = 503
		return {"success": False, "error": "Automation webhooks are disabled."}

	slug = frappe.request.args.get("slug") if frappe.request is not None else None
	if not slug:
		frappe.local.response["http_status_code"] = 404
		return dict(_NOT_FOUND)

	trigger_name = frappe.db.get_value(
		"Automation Trigger",
		{"trigger_type": "Webhook", "webhook_slug": slug, "disabled": 0},
		"name",
	)
	if not trigger_name:
		frappe.local.response["http_status_code"] = 404
		return dict(_NOT_FOUND)

	trigger = frappe.get_doc("Automation Trigger", trigger_name)

	method = (frappe.request.method if frappe.request is not None else "POST").upper()
	if method not in _methods_for(trigger):
		frappe.local.response["http_status_code"] = 405
		return dict(_METHOD_NOT_ALLOWED)

	raw_body = frappe.request.get_data(as_text=False) if frappe.request is not None else b""

	if not _is_authorized(trigger, raw_body):
		frappe.local.response["http_status_code"] = 401
		return dict(_INVALID_KEY)

	if not trigger.automation:
		# Configured but incomplete (no Automation linked yet) -- same
		# externally-observable outcome as a slug that never resolved.
		frappe.local.response["http_status_code"] = 404
		return dict(_NOT_FOUND)

	trigger_context = {
		"type": "webhook",
		"payload": _parse_payload(raw_body),
		"headers": _safe_headers(
			frappe.request.headers if frappe.request is not None else {},
			(_signature_header_name(trigger),),
		),
	}

	try:
		result = run_automation(
			trigger.automation,
			trigger.name,
			trigger_context=trigger_context,
			now=True if (trigger.get("response_mode") or "") == "Sync" else None,
		)
	except Exception:
		frappe.log_error(
			title=f"Automation webhook run failed: {trigger.automation}",
			message=frappe.get_traceback(),
		)
		return _run_failed_response()

	# run_automation() swallows a failed run (it records last_error and returns None, or a dict with
	# success False), so the caller must be told the run did not happen instead of getting a 200.
	# Callers must be idempotent: a failure after tool side effects answers 500 and may be retried.
	if not result or result.get("success") is False:
		return _run_failed_response()

	return {"success": True, "result": result}


def _methods_for(trigger) -> tuple:
	configured = (trigger.get("allowed_methods") or "").strip().upper()
	if not configured:
		return _DEFAULT_METHODS
	if configured == "ANY":
		return _ALL_METHODS
	return (configured,)


def _is_authorized(trigger, raw_body: bytes) -> bool:
	"""Check the request credentials against the trigger's ``auth_mode``.

	Every mode except ``None`` compares against the ``webhook_key`` secret and fails closed when
	no secret is configured. Blank ``auth_mode`` is the legacy ``X-Webhook-Key`` header.
	"""
	mode = (trigger.get("auth_mode") or "Webhook Key").strip()
	if mode == "None":
		return True

	expected = trigger.get_password("webhook_key") or ""
	if not expected:
		return False

	if mode == "Bearer Token":
		header = _authorization_header()
		scheme, _sep, token = header.partition(" ")
		supplied = token.strip() if scheme.lower() == "bearer" else ""
	elif mode == "Basic Auth":
		supplied = _basic_auth_password(_authorization_header())
	elif mode == "Signature":
		return _signature_matches(trigger, expected, raw_body)
	else:
		supplied = frappe.get_request_header("X-Webhook-Key") or ""

	return hmac.compare_digest(supplied.encode(), expected.encode())


def _authorization_header() -> str:
	"""The ``Authorization``-style credential. Frappe validates the real ``Authorization`` header itself and
	answers 401 to any Bearer or Basic value that is not one of its own API tokens, so it never reaches this
	handler; a sender whose secret is the webhook key sends the same value in ``X-Webhook-Authorization``."""
	return frappe.get_request_header("X-Webhook-Authorization") or frappe.get_request_header("Authorization") or ""


def _basic_auth_password(header: str) -> str:
	scheme, _sep, encoded = header.partition(" ")
	if scheme.lower() != "basic":
		return ""
	try:
		decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
	except (ValueError, UnicodeDecodeError):
		return ""
	return decoded.partition(":")[2]


def _signature_header_name(trigger) -> str:
	return (trigger.get("signature_header") or "").strip() or _DEFAULT_SIGNATURE_HEADER


def _signature_matches(trigger, secret: str, raw_body: bytes) -> bool:
	"""HMAC-SHA256 of the raw body keyed with the secret, hex, optionally ``sha256=`` prefixed."""
	supplied = (frappe.get_request_header(_signature_header_name(trigger)) or "").strip()
	supplied = supplied.removeprefix("sha256=")
	digest = hmac.new(secret.encode(), raw_body or b"", hashlib.sha256).hexdigest()
	return hmac.compare_digest(supplied.lower().encode(), digest.encode())


def _run_failed_response() -> dict:
	frappe.local.response["http_status_code"] = 500
	return {"success": False, "error": _("Automation run failed.")}


def _safe_headers(headers, extra_excluded=()) -> dict:
	"""Drop credential-bearing headers before they become trigger_context data."""
	excluded = _EXCLUDED_HEADERS | {h.lower() for h in extra_excluded}
	return {
		key: value
		for key, value in dict(headers or {}).items()
		if key.lower() not in excluded
	}


def _parse_payload(raw_body: bytes):
	"""Best-effort JSON decode of the request body; never raises."""
	if not raw_body:
		return {}
	try:
		return json.loads(raw_body.decode("utf-8"))
	except (UnicodeDecodeError, json.JSONDecodeError):
		return {"raw": raw_body.decode("utf-8", errors="replace")}
