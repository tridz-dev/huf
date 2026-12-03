"""External API caller detection and policy access checks for run_decision."""

from __future__ import annotations

import frappe
from frappe import _


def _is_external_api_caller(origin_type: str) -> bool:
	"""Determine if the caller is an external API caller based on origin_type and request context.

	A caller is external if:
	1. origin_type == 'API' (caller declares it's an API call)
	2. AND the request uses API-key/token authentication (Authorization header present)
	   OR is not authenticated via a valid Desk session cookie.

	This prevents a caller from claiming origin_type='API' while using a Desk session,
	which would allow bypassing API-access checks.
	"""
	if origin_type != "API":
		return False

	# Check if Authorization header is present (API-key or Bearer token auth)
	# In test context with no request object, frappe.get_request_header() raises RuntimeError;
	# catch that and treat as Desk session (request context is available, so if we're in
	# a test without request context, it's likely a Desk-style direct call).
	try:
		auth_header = frappe.get_request_header("Authorization", "")
		if auth_header:
			return True
	except RuntimeError:
		# No request context; check session instead
		pass

	# Check if this is NOT a valid Desk session (session cookie auth)
	# If there's no Authorization header and no valid session, treat as external
	if not frappe.session.get("user"):
		return True

	# If we have a valid session user but still claiming origin_type='API',
	# be conservative and treat as potential external call
	# The authoritative check is: if Authorization header is absent and we have a session,
	# it's a Desk caller, otherwise it's external
	return not hasattr(frappe.session, "sid") or not frappe.session.sid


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
