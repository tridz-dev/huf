"""Device-code login for the Huf CLI (RFC 8628 shaped) on the v1 API.

Flow:
  1. `POST /auth/device/code`    (guest, per-IP rate limited) -> device_code, user_code
  2. user opens `verification_uri` in the web app (session login) and
     `GET /auth/device/lookup` + `POST /auth/device/approve` (or deny)
  3. CLI polls `POST /auth/device/token`; on approval a fresh `Huf API Key`
     owned by the approving user is minted and its secret returned ONCE.

Security notes: only SHA-256 hashes of both codes are stored; codes expire
after 10 minutes; the raw key is never persisted; approval is session-only
(an API key can never mint another key) and requires `developer.keys.manage`;
granted scopes can only be a subset of the requested ones; repeated bad
user codes lock the approving user out for a while.
"""

from __future__ import annotations

import json
import secrets

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import ApiError, AuthorizationError, NotFoundError, RateLimitError, ValidationError
from huf.api.v1.scopes import ALLOWED_SCOPES
from huf.huf.doctype.huf_device_login.huf_device_login import hash_code

DEVICE_CODE_TTL_SECONDS = 600
POLL_INTERVAL_SECONDS = 5
VERIFICATION_PATH = "/huf/cli-login"
# Unambiguous alphabet (no 0/O/1/I/L/U) for codes a human types.
USER_CODE_ALPHABET = "BCDFGHJKMNPQRSTVWXZ23456789"
USER_CODE_LENGTH = 8
DEFAULT_SCOPES = (
	"agents:read",
	"agents:run",
	"conversations:read",
	"conversations:write",
	"runs:read",
	"runs:cancel",
)
DEFAULT_KEY_EXPIRY_DAYS = 90
MAX_KEY_EXPIRY_DAYS = 365
MAX_PENDING_REQUESTS = 1000
MAX_BAD_CODE_ATTEMPTS = 10
LOCKOUT_SECONDS = 900
DOCTYPE = "Huf Device Login"


class _DeviceFlowError(ApiError):
	status_code = 400


class AuthorizationPending(_DeviceFlowError):
	code = "authorization_pending"
	default_message = "The user has not approved this login yet."


class SlowDown(_DeviceFlowError):
	code = "slow_down"
	default_message = "Polling too fast; increase the interval."


class AccessDenied(_DeviceFlowError):
	code = "access_denied"
	default_message = "The user denied this login."


class ExpiredToken(_DeviceFlowError):
	code = "expired_token"
	default_message = "The device code has expired."


class InvalidGrant(_DeviceFlowError):
	code = "invalid_grant"
	default_message = "Unknown or already used device code."


def _payload() -> dict:
	return frappe.local.form_dict


def _loads(value) -> list[str]:
	try:
		out = json.loads(value or "[]")
	except (TypeError, ValueError):
		return []
	return out if isinstance(out, list) else []


def normalize_user_code(code: str | None) -> str:
	return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def _format_user_code(raw: str) -> str:
	return f"{raw[:4]}-{raw[4:]}"


def _parse_scopes(raw, default=DEFAULT_SCOPES) -> list[str]:
	if raw in (None, "", []):
		return list(default)
	if isinstance(raw, str):
		try:
			parsed = json.loads(raw)
		except ValueError:
			parsed = raw.replace(",", " ").split()
	else:
		parsed = raw
	if not isinstance(parsed, (list, tuple)) or not all(isinstance(s, str) for s in parsed):
		raise ValidationError("scopes must be a list of strings.")
	scopes = list(dict.fromkeys(s.strip() for s in parsed if s.strip()))
	if not scopes:
		raise ValidationError("At least one scope is required.")
	unknown = sorted(set(scopes) - ALLOWED_SCOPES)
	if unknown:
		raise ValidationError(f"Unknown scope(s): {', '.join(unknown)}")
	return scopes


def _is_expired(row) -> bool:
	return get_datetime(row.expires_at) < now_datetime()


# --- 1. device code -------------------------------------------------------------


def handle_device_code(context: RequestContext, **_params) -> dict:
	"""POST /auth/device/code - start a device login (guest)."""
	payload = _payload()
	scopes = _parse_scopes(payload.get("scopes"))
	client_name = str(payload.get("client_name") or "huf-cli").strip()[:100] or "huf-cli"

	if frappe.db.count(DOCTYPE, {"status": "Pending", "expires_at": [">", now_datetime()]}) >= MAX_PENDING_REQUESTS:
		raise RateLimitError("Too many pending device logins. Try again later.", retry_after=60)

	device_code = secrets.token_urlsafe(32)
	raw_user_code = "".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(USER_CODE_LENGTH))
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"status": "Pending",
			"client_name": client_name,
			"requested_scopes": json.dumps(scopes),
			"device_code_hash": hash_code(device_code),
			"user_code_hash": hash_code(raw_user_code),
			"expires_at": add_to_date(now_datetime(), seconds=DEVICE_CODE_TTL_SECONDS),
		}
	)
	doc.insert(ignore_permissions=True)
	frappe.db.commit()

	base = frappe.utils.get_url().rstrip("/")
	user_code = _format_user_code(raw_user_code)
	uri = f"{base}{VERIFICATION_PATH}"
	return {
		"device_code": device_code,
		"user_code": user_code,
		"verification_uri": uri,
		"verification_uri_complete": f"{uri}?user_code={user_code}",
		"expires_in": DEVICE_CODE_TTL_SECONDS,
		"interval": POLL_INTERVAL_SECONDS,
	}


# --- 2. approval (session only) ---------------------------------------------------


def _require_approver(context: RequestContext) -> str:
	if context.auth_mode != AuthMode.SESSION or not context.user or context.user == "Guest":
		raise AuthorizationError("Device logins can only be approved from a signed-in browser session.")
	from huf.permissions import has_capability

	if not has_capability(context.user, "developer.keys.manage"):
		raise AuthorizationError("You don't have permission to manage developer API keys.")
	return context.user


def _lockout_key(user: str) -> str:
	return f"huf_device_login_bad_codes:{user}"


def _check_lockout(user: str) -> None:
	if int(frappe.cache.get_value(_lockout_key(user)) or 0) >= MAX_BAD_CODE_ATTEMPTS:
		raise RateLimitError("Too many invalid codes. Try again later.", retry_after=LOCKOUT_SECONDS)


def _record_bad_code(user: str) -> None:
	key = _lockout_key(user)
	count = int(frappe.cache.get_value(key) or 0) + 1
	frappe.cache.set_value(key, count, expires_in_sec=LOCKOUT_SECONDS)


def _find_pending(user: str, user_code: str | None, for_update: bool = False):
	"""Look up a live Pending row by user code, counting misses toward lockout."""
	_check_lockout(user)
	normalized = normalize_user_code(user_code)
	name = (
		frappe.db.get_value(DOCTYPE, {"user_code_hash": hash_code(normalized)}, "name")
		if len(normalized) == USER_CODE_LENGTH
		else None
	)
	row = frappe.db.get_value(DOCTYPE, name, "*", as_dict=True, for_update=for_update) if name else None
	if row is None:
		_record_bad_code(user)
		raise NotFoundError("Unknown or expired code.")
	if _is_expired(row) or row.status != "Pending":
		raise NotFoundError("Unknown or expired code.")
	return row


def handle_device_lookup(context: RequestContext, **_params) -> dict:
	"""GET /auth/device/lookup?user_code= - what is being requested (session only)."""
	user = _require_approver(context)
	row = _find_pending(user, _payload().get("user_code"))
	return {
		"client_name": row.client_name,
		"requested_scopes": _loads(row.requested_scopes),
		"expires_at": str(row.expires_at),
		"default_expires_in_days": DEFAULT_KEY_EXPIRY_DAYS,
		"max_expires_in_days": MAX_KEY_EXPIRY_DAYS,
	}


def handle_device_approve(context: RequestContext, **_params) -> dict:
	"""POST /auth/device/approve - approve or deny a pending login (session only)."""
	user = _require_approver(context)
	payload = _payload()
	decision = str(payload.get("decision") or "approve").lower()
	if decision not in ("approve", "deny"):
		raise ValidationError("decision must be 'approve' or 'deny'.")

	row = _find_pending(user, payload.get("user_code"), for_update=True)
	doc = frappe.get_doc(DOCTYPE, row.name)

	if decision == "deny":
		doc.db_set({"status": "Denied", "approved_by": user})
		frappe.db.commit()
		return {"status": "Denied"}

	requested = _loads(row.requested_scopes)
	granted = _parse_scopes(payload.get("scopes"), default=requested)
	extra = sorted(set(granted) - set(requested))
	if extra:
		raise ValidationError(f"Cannot grant scopes that were not requested: {', '.join(extra)}")

	days = payload.get("expires_in_days")
	try:
		days = DEFAULT_KEY_EXPIRY_DAYS if days in (None, "") else int(days)
	except (TypeError, ValueError):
		raise ValidationError("expires_in_days must be an integer.")
	if not 1 <= days <= MAX_KEY_EXPIRY_DAYS:
		raise ValidationError(f"expires_in_days must be between 1 and {MAX_KEY_EXPIRY_DAYS}.")

	label = str(payload.get("label") or f"{row.client_name or 'huf-cli'} (device login)").strip()[:140]
	doc.db_set(
		{
			"status": "Approved",
			"approved_by": user,
			"approved_scopes": json.dumps(granted),
			"key_expires_in_days": days,
			"key_label": label,
		}
	)
	frappe.db.commit()
	return {"status": "Approved", "scopes": granted, "expires_in_days": days}


# --- 3. token polling (guest) ------------------------------------------------------


def _mint_key(row) -> tuple[str, str, object]:
	from huf.huf.doctype.huf_api_key.huf_api_key import generate_key

	key_id, raw_secret = generate_key()
	expires_at = add_to_date(now_datetime(), days=row.key_expires_in_days or DEFAULT_KEY_EXPIRY_DAYS)
	key = frappe.new_doc("Huf API Key")
	key.key_id = key_id
	key.label = row.key_label or "huf-cli (device login)"
	key.scopes = row.approved_scopes
	key.agent_restriction_mode = "all"
	key.expires_at = expires_at
	key.status = "Active"
	key._raw_secret = raw_secret
	# `Huf API Key.has_permission` ignores the ignore_permissions flag, and the
	# poller is a Guest. Insert as the approving user instead: the key is owned
	# by them and their `developer.keys.manage` capability is re-checked now.
	previous_user = frappe.session.user
	frappe.set_user(row.approved_by)
	try:
		key.insert()
	except frappe.PermissionError:
		raise AccessDenied("The approving user can no longer manage API keys.")
	finally:
		frappe.set_user(previous_user)
	return key.name, raw_secret, expires_at


def handle_device_token(context: RequestContext, **_params) -> dict:
	"""POST /auth/device/token - poll for the minted key (guest)."""
	device_code = str(_payload().get("device_code") or "").strip()
	if not device_code:
		raise ValidationError("device_code is required.")

	name = frappe.db.get_value(DOCTYPE, {"device_code_hash": hash_code(device_code)}, "name")
	if not name:
		raise InvalidGrant()
	row = frappe.db.get_value(DOCTYPE, name, "*", as_dict=True, for_update=True)

	if row.status == "Consumed":
		raise InvalidGrant()
	if _is_expired(row):
		raise ExpiredToken()
	if row.status == "Denied":
		raise AccessDenied()

	now = now_datetime()
	if row.status == "Pending":
		too_fast = (
			row.last_polled_at
			and (now - get_datetime(row.last_polled_at)).total_seconds() < POLL_INTERVAL_SECONDS
		)
		frappe.db.set_value(DOCTYPE, name, "last_polled_at", now, update_modified=False)
		frappe.db.commit()
		raise SlowDown() if too_fast else AuthorizationPending()

	# Approved: mint exactly once (row is locked FOR UPDATE).
	key_name, raw_secret, expires_at = _mint_key(row)
	frappe.db.set_value(DOCTYPE, name, {"status": "Consumed", "issued_key": key_name}, update_modified=False)
	frappe.db.commit()
	return {
		"token_type": "api_key",
		"api_key": raw_secret,
		"key_id": key_name,
		"user": row.approved_by,
		"scopes": _loads(row.approved_scopes),
		"expires_at": str(expires_at),
	}
