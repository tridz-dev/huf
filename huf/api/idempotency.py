"""One ``Idempotency-Key`` contract for side-effecting calls, on ``/api/method`` and on the v1 API.

A caller sends the key as the ``Idempotency-Key`` header, or as an ``idempotency_key`` argument of an
``/api/method`` call. The key is scoped to the user, the credential (API key or session) and the route, so
two callers never share one.

* The first call runs and its result is stored for 24 hours.
* The same key and the same body replays the stored result with ``idempotent_replay: true``
  (and the ``Idempotent-Replayed`` header on v1 routes). Nothing runs twice.
* The same key with a different body raises ``IdempotencyConflictError`` (HTTP 409, ``idempotency_conflict``).
* Two requests with the same key at the same time are serialized by a lock: one runs, the other replays.
* A call that raises, or that returns a failure (``success`` false or an ``error``), is not stored, so the
  caller can retry it with the same key.
* A call without a key behaves exactly as before.

Results of ordinary calls live in Redis (``run_idempotent``). WhatsApp sends use the durable
``WhatsApp Send Key`` table (``send_keys.run_once_rest``) because a lost key could mean a second message to a
customer; the agent-tool sends use the same table. Keys are never logged and never stored in clear text.
"""

from __future__ import annotations

import functools
import hashlib
import json
from collections.abc import Callable
from typing import Any

import frappe

from huf.api.v1.errors import ApiError

HEADER = "Idempotency-Key"
KWARG = "idempotency_key"
MAX_KEY_LENGTH = 200
TTL_SECONDS = 24 * 60 * 60
LOCK_SECONDS = 120
LOCK_WAIT_SECONDS = 30
REPLAYED_HEADER = "Idempotent-Replayed"
_FAILED_STATUSES = {"error", "refused", "failed", "needs_template"}  # channel reply API results


class IdempotencyConflictError(ApiError, frappe.ValidationError):
	"""The key was already used with a different request."""

	status_code = 409
	http_status_code = 409
	code = "idempotency_conflict"
	default_message = "This Idempotency-Key was already used with a different request."


class InvalidIdempotencyKeyError(ApiError, frappe.ValidationError):
	status_code = 400
	http_status_code = 400
	code = "invalid_idempotency_key"
	default_message = f"Idempotency-Key must be at most {MAX_KEY_LENGTH} characters."


def _digest(*parts: Any) -> str:
	return hashlib.sha256(json.dumps(list(parts), sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def read_key(kwargs: dict | None = None) -> str | None:
	"""The caller's key from the ``Idempotency-Key`` header, else the ``idempotency_key`` argument or form field; None when absent."""
	value = None
	try:
		value = frappe.request.headers.get(HEADER) if frappe.request else None
	except Exception:
		value = None
	if not value and kwargs:
		value = kwargs.get(KWARG)
	if not value:
		# Frappe drops arguments a function does not declare before calling it, so an HTTP caller's
		# `idempotency_key` is only still visible in the request form.
		value = (getattr(frappe.local, "form_dict", None) or {}).get(KWARG)
	value = str(value).strip() if value is not None else ""
	if len(value) > MAX_KEY_LENGTH:
		raise InvalidIdempotencyKeyError()
	return value or None


def request_credential() -> str:
	"""An opaque id for the credential of the current request ('' for a session). Never the secret itself."""
	try:
		headers = frappe.request.headers if frappe.request else {}
		secret = headers.get("X-Huf-Api-Key") or headers.get("Authorization") or ""
	except Exception:
		return ""
	return _digest("credential", secret)[:32] if secret else ""


def body_hash(body: Any) -> str:
	return _digest("body", body)


def _is_failure(result: Any) -> bool:
	if not isinstance(result, dict):
		return False
	return result.get("success") is False or bool(result.get("error")) or result.get("status") in _FAILED_STATUSES


def _replay(stored: Any, replay_header: bool) -> Any:
	if replay_header:
		from huf.api.v1.responses import add_response_header

		add_response_header(REPLAYED_HEADER, "true")
	return {**stored, "idempotent_replay": True} if isinstance(stored, dict) else stored


def run_idempotent(
	*, user: str, credential: str, route: str, key: str, body: Any, fn: Callable[[], Any], replay_header: bool = False
) -> Any:
	"""Run ``fn`` once per (user, credential, route, key) and replay its result for 24 hours.

	``body`` is anything JSON-like that identifies the request; a different body under the same key is a conflict.
	"""
	digest = _digest("idem", user, credential, route, key)
	cache_key = f"huf_idem:{digest}"
	wanted = body_hash(body)
	lock = frappe.cache.lock(f"huf_idem_lock:{digest}", timeout=LOCK_SECONDS, blocking_timeout=LOCK_WAIT_SECONDS)
	if not lock.acquire():
		raise IdempotencyConflictError("A request with this Idempotency-Key is still in progress.")
	try:
		stored = frappe.cache.get_value(cache_key)
		if stored:
			if stored["hash"] != wanted:
				raise IdempotencyConflictError()
			return _replay(stored["response"], replay_header)
		result = fn()
		if not _is_failure(result):
			frappe.cache.set_value(cache_key, {"hash": wanted, "response": result}, expires_in_sec=TTL_SECONDS)
		return result
	finally:
		try:
			lock.release()
		except Exception:
			pass  # the lock expired or was already released

def idempotent(route: str | None = None, store: Callable | None = None) -> Callable:
	"""Decorator for a whitelisted ``/api/method`` function: honour ``Idempotency-Key`` / ``idempotency_key``.

	Put it under ``@frappe.whitelist`` (and ``@rate_limit``) and above any wrapper that turns errors into
	result dicts. By default the result is kept in Redis. A feature that needs a durable record passes a
	``store(claim, route, kwargs, body_hash, fn)`` callable (WhatsApp sends use the Send Key table through
	``idempotent_send`` in the send_keys module); ``claim`` is a 64-character id scoped to user, credential,
	route and key.
	"""

	def decorate(fn: Callable) -> Callable:
		name = route or f"{fn.__module__}.{fn.__qualname__}"

		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			key = read_key(kwargs)
			kwargs.pop(KWARG, None)
			(getattr(frappe.local, "form_dict", None) or {}).pop(KWARG, None)
			if not key:
				return fn(*args, **kwargs)
			user, credential = frappe.session.user, request_credential()
			body = {"args": list(args), "kwargs": kwargs}
			if store:
				claim = _digest("rest", user, credential, name, key)
				return store(claim, name, kwargs, body_hash(body), lambda: fn(*args, **kwargs))
			return run_idempotent(
				user=user, credential=credential, route=name, key=key, body=body, fn=lambda: fn(*args, **kwargs)
			)

		return wrapper

	return decorate
