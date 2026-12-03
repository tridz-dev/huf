"""External API caller detection and policy access checks for run_decision."""

from __future__ import annotations

import frappe
from frappe import _


def _has_authorization_header() -> bool:
	try:
		return bool(frappe.get_request_header("Authorization", ""))
	except RuntimeError:
		return False


def _is_external_api_caller(origin_type: str | None = None) -> bool:
	"""Decide from the request itself whether the caller is external (API key / token).

	External when an ``Authorization`` header is present, or when the request carries no
	Desk session id (token-authenticated users have none), or when the caller declares
	``origin_type == 'API'`` without a session id. The declared ``origin_type`` can only
	ever add restrictions: a caller cannot leave the external class by declaring
	``Playground``.
	"""
	if _has_authorization_header():
		return True

	if not frappe.session.get("user"):
		return True

	has_sid = bool(getattr(frappe.session, "sid", None))
	if getattr(frappe, "request", None) and not has_sid:
		return True

	return origin_type == "API" and not has_sid


def _check_external_api_access(policy: str | None) -> None:
	"""Check if the caller has API access for the policy when making an external API call.

	Requires:
	1. The policy (if specified) has allow_api_access enabled

	Raises frappe.PermissionError if the policy does not allow API access.
	"""
	if not policy:
		return

	allow_api_access = frappe.db.get_value("Decision Policy", policy, "allow_api_access")
	if not allow_api_access:
		frappe.throw(
			_("Policy {0} does not allow API access. Contact the policy owner to enable it.").format(policy),
			frappe.PermissionError
		)
