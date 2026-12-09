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

Auth follows the trigger's ``auth_mode`` (see ``is_authenticated``); by
default the secret stored on the ``webhook_key`` field must be supplied via
an ``X-Webhook-Key`` request header. ``allowed_methods`` and ``response_mode``
are honoured too (``payload_mapping`` is still out of scope). Headers, not the query string or body, are the convention
here specifically so the secret never lands in access logs or inside the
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
import time

import frappe
from frappe import _

# Headers never forwarded into trigger_context: credentials that must not be
# echoed back into automation prompts, logs, or (eventually) chat history.
_EXCLUDED_HEADERS = frozenset({"authorization", "cookie", "x-webhook-key", "x-signature", "x-webhook-authorization"})

# Generic messages for the two failure modes that must not leak details:
# unknown/disabled/wrong-type slugs, and slugs that resolve but whose key
# check fails. Neither message names the automation, the trigger, or why a
# slug didn't resolve (unknown vs. disabled vs. wrong trigger_type all look
# identical from the outside).
_NOT_FOUND = {"success": False, "error": "Not found."}
_INVALID_KEY = {"success": False, "error": "Invalid webhook key."}


_ALL_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
# Blank ``allowed_methods`` keeps the original behaviour (GET and POST).
_DEFAULT_METHODS = frozenset({"GET", "POST"})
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

	raw_body = frappe.request.get_data(as_text=False) if frappe.request is not None else b""
	if not is_authenticated(trigger, raw_body):
		frappe.local.response["http_status_code"] = 401
		return dict(_INVALID_KEY)

	# Method is checked after auth so an unauthenticated prober cannot tell a valid slug (405) from an unknown one.
	method = (frappe.request.method if frappe.request is not None else "POST").upper()
	if method not in allowed_methods(trigger):
		frappe.local.response["http_status_code"] = 405
		return dict(_METHOD_NOT_ALLOWED)

	if not trigger.automation:
		# Configured but incomplete (no Automation linked yet) -- same
		# externally-observable outcome as a slug that never resolved.
		frappe.local.response["http_status_code"] = 404
		return dict(_NOT_FOUND)

	if (trigger.auth_mode or "") == "None" and frappe.db.get_value("Automation", trigger.automation, "run_as_user"):
		# An open endpoint must never run with a configured (possibly privileged) identity.
		frappe.local.response["http_status_code"] = 403
		return {"success": False, "error": _("Auth mode None is not allowed for an Automation with Run As User.")}

	guest_error = _guest_agent_error(trigger)
	if guest_error:
		frappe.local.response["http_status_code"] = 403
		return {"success": False, "error": guest_error}

	trigger_context = {
		"type": "webhook",
		"payload": _parse_payload(raw_body),
		"headers": _safe_headers(
			frappe.request.headers if frappe.request is not None else {}, trigger.signature_header
		),
	}

	if (trigger.response_mode or "") == "Async":
		# Accepted: run in the background and answer 202 now, so callers never wait on the agent run.
		frappe.enqueue(
			"huf.ai.automation.runner.run_automation",
			queue="default",
			automation_name=trigger.automation,
			trigger_name=trigger.name,
			trigger_context=trigger_context,
		)
		frappe.local.response["http_status_code"] = 202
		return {"success": True, "accepted": True}

	try:
		result = run_automation(trigger.automation, trigger.name, trigger_context=trigger_context)
	except Exception:
		frappe.log_error(
			title=f"Automation webhook run failed: {trigger.automation}",
			message=frappe.get_traceback(),
		)
		frappe.local.response["http_status_code"] = 500
		return {"success": False, "error": _("Automation run failed.")}

	# run_automation() swallows a failed run (it records last_error and returns None, or a dict with
	# success False), so the caller must be told the run did not happen instead of getting a 200.
	if not result or result.get("success") is False:
		frappe.local.response["http_status_code"] = 500
		return {"success": False, "error": _("Automation run failed.")}

	if (trigger.response_mode or "") == "Sync" and result.get("queued") and result.get("agent_run_id"):
		# The agent run was queued on a worker: hold the response until it finishes (bounded).
		return _await_run_guarded(result, _sync_timeout(trigger))

	return {"success": True, "result": result}


SYNC_DEFAULT_TIMEOUT_S = 60
# Frappe's default gunicorn worker timeout is 120s (bench ``http_timeout``); waiting longer gets the
# worker killed mid-wait and the caller a bare 502/504. Stay well under it.
SYNC_MAX_TIMEOUT_S = 110
_SYNC_WORKER_MARGIN_S = 10
# Each waiting Sync webhook holds a web worker, so only this many may wait at once per site; extra
# callers get the immediate 202 with agent_run_id instead of tying up the site.
SYNC_MAX_CONCURRENT = 4
_SYNC_SLOTS_KEY = "huf_webhook_sync_waiters"
_SYNC_POLL_S = 0.5
_RUN_PENDING = ("Queued", "Started")


def _sync_timeout(trigger) -> int:
	"""Seconds a Sync webhook waits for its run: the trigger's ``sync_timeout_seconds``, default 60, capped at 110s or the site http_timeout minus 10s, whichever is lower."""
	configured = trigger.get("sync_timeout_seconds")
	if isinstance(configured, bool) or not isinstance(configured, (int, float, str)):
		return SYNC_DEFAULT_TIMEOUT_S
	try:
		configured = int(configured)
	except ValueError:
		return SYNC_DEFAULT_TIMEOUT_S
	if configured <= 0:
		return SYNC_DEFAULT_TIMEOUT_S
	cap = SYNC_MAX_TIMEOUT_S
	http_timeout = frappe.conf.get("http_timeout")
	if isinstance(http_timeout, (int, float)) and not isinstance(http_timeout, bool):
		cap = min(cap, max(1, int(http_timeout) - _SYNC_WORKER_MARGIN_S))
	return min(configured, cap)


def _await_run_guarded(result: dict, timeout_s: int) -> dict:
	"""Wait for the run only while a waiter slot is free; otherwise answer 202 with the run id at once."""
	cache = frappe.cache
	try:
		waiting = cache.incrby(_SYNC_SLOTS_KEY, 1)
		cache.expire(_SYNC_SLOTS_KEY, timeout_s + 30)  # self-heal if a worker dies before releasing
	except Exception:
		waiting = 1  # cache down: fail open rather than break webhooks
		cache = None
	try:
		if waiting > SYNC_MAX_CONCURRENT:
			frappe.local.response["http_status_code"] = 202
			return {"success": True, "accepted": True, "busy": True, "agent_run_id": result["agent_run_id"],
				"status": result.get("status")}
		return _await_run(result, timeout_s)
	finally:
		if cache is not None:
			try:
				cache.decrby(_SYNC_SLOTS_KEY, 1)
			except Exception:
				pass


def _await_run(result: dict, timeout_s: int) -> dict:
	"""Poll the queued Agent Run until it finishes; answer its response, 500 on failure, 202 on timeout."""
	run_id = result["agent_run_id"]
	deadline = time.monotonic() + timeout_s
	row = None
	# Persist earlier request writes once (the run is already enqueued), so per-poll rollbacks lose nothing.
	frappe.db.commit()
	while True:
		# Rollback only ends the read snapshot so the worker's committed status change becomes visible.
		frappe.db.rollback()
		row = frappe.db.get_value("Agent Run", run_id, ["status", "response", "error_message"], as_dict=True)
		if not row or row.get("status") not in _RUN_PENDING:
			break
		if time.monotonic() >= deadline:
			frappe.local.response["http_status_code"] = 202
			return {"success": True, "accepted": True, "timed_out": True, "agent_run_id": run_id,
				"status": row.get("status")}
		time.sleep(_SYNC_POLL_S)
	if not row or row.get("status") != "Success":
		frappe.log_error(
			title=f"Automation webhook run failed: {run_id}",
			message=(row or {}).get("error_message") or "Agent Run missing or not successful",
		)
		frappe.local.response["http_status_code"] = 500
		return {"success": False, "error": _("Automation run failed."), "agent_run_id": run_id}
	return {"success": True, "result": {**result, "queued": False, "status": "Success", "response": row.get("response")}}


def _guest_agent_error(trigger):
	"""Auth mode None runs as Guest: say so clearly when the Automation's agent is not guest-enabled."""
	if (trigger.auth_mode or "") != "None" or frappe.session.user != "Guest":
		return None
	auto = frappe.db.get_value("Automation", trigger.automation, ["target_type", "agent"], as_dict=True)
	if not isinstance(auto, dict) or auto.get("target_type") == "Agent Procedure" or not auto.get("agent"):
		return None
	if frappe.db.get_value("Agent", auto["agent"], "allow_guest"):
		return None
	return _(
		"Auth mode None runs as a guest, but this Automation's agent does not have Allow Guest enabled. "
		"Enable Allow Guest on the agent, or use another auth mode with Run As User."
	)


def allowed_methods(trigger) -> frozenset:
	"""HTTP methods the trigger accepts: blank = GET and POST, ANY = every routed method."""
	configured = (trigger.allowed_methods or "").strip().upper()
	if not configured:
		return _DEFAULT_METHODS
	if configured == "ANY":
		return frozenset(_ALL_METHODS)
	return frozenset({configured})


def is_authenticated(trigger, raw_body: bytes) -> bool:
	"""Check the request against the trigger's ``auth_mode`` (blank = Webhook Key).

	* None: no credentials required (the slug alone selects the trigger); refused when the Automation has run_as_user.
	* Webhook Key: the key in ``X-Webhook-Key``. Bearer Token / Basic Auth compare the webhook key carried in
	  ``X-Webhook-Authorization`` (falling back to ``Authorization``) as a Bearer token or the Basic password.
	* Signature: hex HMAC-SHA256 of the raw body, keyed with ``secret``, in ``signature_header``
	  (default ``X-Signature``; an optional ``sha256=`` prefix is accepted).
	"""
	mode = trigger.auth_mode or "Webhook Key"
	if mode == "None":
		return True
	if mode == "Signature":
		secret = (trigger.get_password("secret", raise_exception=False) or "").encode()
		header = (trigger.signature_header or "").strip() or "X-Signature"
		supplied = (frappe.get_request_header(header) or "").strip()
		if supplied.lower().startswith("sha256="):
			supplied = supplied[7:]
		if not secret or not supplied:
			return False
		expected = hmac.new(secret, raw_body or b"", hashlib.sha256).hexdigest()
		return hmac.compare_digest(supplied.lower().encode("utf-8"), expected.encode("ascii"))
	supplied_key = frappe.get_request_header("X-Webhook-Key") or ""
	if mode in ("Bearer Token", "Basic Auth"):
		# Frappe answers 401 to a Bearer/Basic value in ``Authorization`` that is not its own API token, so a
		# sender whose credential is the webhook key sends it in ``X-Webhook-Authorization`` instead.
		header = frappe.get_request_header("X-Webhook-Authorization") or frappe.get_request_header("Authorization") or ""
		scheme, _sep, value = header.partition(" ")
		value = value.strip()
		if mode == "Bearer Token":
			supplied_key = value if scheme.lower() == "bearer" else ""
		else:
			try:
				supplied_key = base64.b64decode(value, validate=True).decode("utf-8").partition(":")[2] if scheme.lower() == "basic" else ""
			except (ValueError, UnicodeDecodeError):
				supplied_key = ""
	expected_key = trigger.get_password("webhook_key", raise_exception=False) or ""
	return bool(expected_key) and hmac.compare_digest(supplied_key.encode("utf-8"), expected_key.encode("utf-8"))


def _safe_headers(headers, signature_header=None) -> dict:
	"""Drop credential-bearing headers (incl. the custom signature header) before they become trigger_context data."""
	excluded = _EXCLUDED_HEADERS | {(signature_header or "").strip().lower()} - {""}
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
