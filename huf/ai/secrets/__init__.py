"""Short-lived secret stash: keeps credentials out of LLM context and run logs.

The UI (or an ``ask_user`` secret form) calls ``stash_secret`` with plaintext
values and receives an opaque ``credentials_ref``. Agent tools only ever see
the ref; ``resolve_and_consume`` swaps it for plaintext server-side, once.
"""

from __future__ import annotations

import contextvars
import json
import re
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import frappe
from frappe import _
from frappe.utils import now_datetime

STASH_TTL_MINUTES = 30
STASH_RATE_LIMIT_PER_HOUR = 20  # default; site config can raise it (see ``stash_rate_limit``)
RATE_LIMIT_CONF = "huf_secret_stash_rate_limit_per_hour"  # site config: int, every user
USER_RATE_LIMITS_CONF = "huf_secret_stash_user_rate_limits"  # site config: {"user@example.com": int}
MASK = "***REDACTED***"

# ---------------------------------------------------------------------------
# Agent tool-execution marker (set by the tool invocation paths, never by a caller arg)
# ---------------------------------------------------------------------------
_in_agent_tool_call: contextvars.ContextVar = contextvars.ContextVar("huf_in_agent_tool_call", default=False)


@contextmanager
def agent_tool_context():
	token = _in_agent_tool_call.set(True)
	try:
		yield
	finally:
		_in_agent_tool_call.reset(token)


def in_agent_tool_call() -> bool:
	return bool(_in_agent_tool_call.get())


# ---------------------------------------------------------------------------
# Stash
# ---------------------------------------------------------------------------
def stash_rate_limit(user: str) -> int:
	"""Stashes per hour ``user`` may create: a per-user site-config entry, else the site-wide value, else 20.

	An integration user that creates one stash per managed channel needs more than a person does, so the
	operator raises it in site config instead of the code carrying a special case.
	"""
	per_user = frappe.conf.get(USER_RATE_LIMITS_CONF)
	for value in ((per_user or {}).get(user) if isinstance(per_user, dict) else None, frappe.conf.get(RATE_LIMIT_CONF)):
		if isinstance(value, int) and not isinstance(value, bool) and value > 0:
			return value
	return STASH_RATE_LIMIT_PER_HOUR


def _rate_limit(user: str) -> None:
	since = now_datetime() - timedelta(hours=1)
	count = frappe.db.count("Huf Secret Stash", {"owner": user, "creation": [">", since]})
	if count >= stash_rate_limit(user):
		frappe.throw(_("Too many secret stashes; try again later."), frappe.TooManyRequestsError)


@frappe.whitelist(methods=["POST"])
def stash_secret(values, purpose: str, gateway: str | None = None) -> dict[str, Any]:
	"""Store secret values; return ``{"credentials_ref", "fields"}`` (never the values)."""
	from huf.permissions import has_capability

	user = frappe.session.user
	if not has_capability(user, "system.integrations.manage"):
		frappe.throw(_("Not permitted to stash integration secrets."), frappe.PermissionError)
	if isinstance(values, str):
		try:
			values = json.loads(values)
		except ValueError:
			frappe.throw(_("values must be a JSON object."))
	if not isinstance(values, dict) or not values:
		frappe.throw(_("values must be a non-empty object."))
	if not purpose:
		frappe.throw(_("purpose is required."))

	_rate_limit(user)

	doc = frappe.get_doc(
		{
			"doctype": "Huf Secret Stash",
			"purpose": purpose,
			"gateway": gateway or None,
			"expires_at": now_datetime() + timedelta(minutes=STASH_TTL_MINUTES),
			"consumed": 0,
			"field_names": ", ".join(str(k) for k in values),
			"secret_fields": [{"field_id": str(k), "value": str(v)} for k, v in values.items()],
		}
	)
	doc.insert(ignore_permissions=True)  # the capability check above is the gate: a service role has no DocType permission
	return {"credentials_ref": doc.name, "fields": [str(k) for k in values]}


def inspect_stash(ref: str, user: str | None = None) -> dict[str, Any]:
	"""Say whether ``ref`` could be consumed by ``user`` now, without consuming it or reading any value.

	Returns ``{"state": "ok" | "unknown" | "forbidden" | "consumed" | "expired", "fields": [...]}``; ``fields``
	are the names the stash holds (never the values).
	"""
	user = user or frappe.session.user
	if not ref or not frappe.db.exists("Huf Secret Stash", ref):
		return {"state": "unknown", "fields": []}
	row = frappe.db.get_value(
		"Huf Secret Stash", ref, ["owner", "consumed", "expires_at", "field_names"], as_dict=True
	)
	fields = [f.strip() for f in (row.field_names or "").split(",") if f.strip()]
	if row.owner != user:
		return {"state": "forbidden", "fields": []}
	if row.consumed:
		return {"state": "consumed", "fields": fields}
	if row.expires_at and frappe.utils.get_datetime(row.expires_at) < now_datetime():
		return {"state": "expired", "fields": fields}
	return {"state": "ok", "fields": fields}


def resolve_and_consume(ref: str, user: str | None = None) -> dict[str, str]:
	"""Return the stashed plaintext once. Raises on owner mismatch/expiry/reuse."""
	user = user or frappe.session.user
	if not ref or not frappe.db.exists("Huf Secret Stash", ref):
		frappe.throw(_("Unknown credentials_ref."), frappe.ValidationError)
	doc = frappe.get_doc("Huf Secret Stash", ref)
	if doc.owner != user:
		frappe.throw(_("credentials_ref does not belong to you."), frappe.PermissionError)
	if doc.consumed:
		frappe.throw(_("credentials_ref was already used."), frappe.ValidationError)
	if doc.expires_at and frappe.utils.get_datetime(doc.expires_at) < now_datetime():
		frappe.throw(_("credentials_ref has expired."), frappe.ValidationError)
	out = {row.field_id: row.get_password("value", raise_exception=False) or "" for row in doc.secret_fields}
	doc.db_set({"consumed": 1, "consumed_at": now_datetime()}, update_modified=False)
	_wipe_values(doc)
	return out


def _wipe_values(doc) -> None:
	"""Drop the stored plaintext (child rows + __Auth entries) once consumed."""
	from frappe.utils.password import delete_all_passwords_for

	for row in doc.secret_fields:
		delete_all_passwords_for(row.doctype, row.name)
	frappe.db.delete("Huf Secret Stash Field", {"parent": doc.name})


def purge_expired() -> None:
	"""Scheduler: delete expired or consumed stashes."""
	names = frappe.get_all(
		"Huf Secret Stash",
		or_filters=[["consumed", "=", 1], ["expires_at", "<", now_datetime()]],
		pluck="name",
	)
	for name in names:
		frappe.delete_doc("Huf Secret Stash", name, ignore_permissions=True, force=True)


# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(r"EAA[A-Za-z0-9]{10,}")
_SECRET_KEY_RE = re.compile(r"(token|secret|password|app_secret|access_token|api_key)", re.I)


def redact(obj: Any) -> Any:
	"""Return a copy of ``obj`` with token shapes and secret-keyed values masked."""
	if isinstance(obj, str):
		return _TOKEN_RE.sub(MASK, obj)
	if isinstance(obj, dict):
		out = {}
		for k, v in obj.items():
			if isinstance(k, str) and _SECRET_KEY_RE.search(k) and isinstance(v, str) and len(v) >= 8:
				out[k] = MASK
			else:
				out[k] = redact(v)
		return out
	if isinstance(obj, (list, tuple)):
		return [redact(v) for v in obj]
	return obj


def redact_json_field(value: Any) -> Any:
	"""Redact a JSON-field value that may be a dict/list or a JSON/plain string."""
	if value is None or value == "":
		return value
	if isinstance(value, str):
		try:
			parsed = json.loads(value)
		except ValueError:
			return redact(value)
		return json.dumps(redact(parsed), default=str)
	return redact(value)
