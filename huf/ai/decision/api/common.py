"""Shared helpers for the Decision Runtime API."""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from huf.permissions import has_capability



def require_capability(capability: str) -> None:
	"""Throw a PermissionError unless the current session user holds ``capability``."""
	if not has_capability(frappe.session.user, capability):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _is_admin(user: str | None = None) -> bool:
	return has_capability(user or frappe.session.user, "decision.admin")


def _json_arg(value: Any) -> Any:
	"""Decode a JSON-string argument (how dict/list kwargs usually arrive over HTTP).

	Matches the existing convention (e.g. ``huf/ai/flow_api.py``:
	``json.loads(x) if isinstance(x, str) else x``) -- a caller that already passed a
	dict/list (Desk JS, or a Python test calling the function directly) is left alone.
	"""
	if isinstance(value, str):
		stripped = value.strip()
		if not stripped:
			return None
		return json.loads(stripped)
	return value


def json_arg_or_400(value: Any, name: str) -> Any:
	"""``_json_arg`` that turns undecodable text into a 400 ValidationError instead of a 500."""
	try:
		return _json_arg(value)
	except ValueError:
		frappe.local.response["http_status_code"] = 400
		frappe.throw(frappe._("{0} must be valid JSON.").format(name), frappe.ValidationError)


def check_agent_run_owner(agent_run: str | None) -> None:
	"""Reject an ``agent_run`` reference the caller does not own (fail closed).

	Decision admins (Administrator, System Manager, ``decision.admin``) may reference any run.
	"""
	if not agent_run:
		return
	if _is_admin():
		return
	owner = frappe.db.get_value("Agent Run", agent_run, "owner")
	if owner and owner == frappe.session.user:
		return
	frappe.local.response["http_status_code"] = 403
	frappe.throw(frappe._("You cannot attach a decision to an Agent Run you do not own."), frappe.PermissionError)


# -- run_decision ----------------------------------------------------------------------------


# -- REST v1 scope -> capability mapping ------------------------------------------------------

#: A REST API key needs the scope AND its user needs the mapped capability (contract section 7).
REST_SCOPE_CAPABILITY: dict[str, str] = {
	"decisions:read": "decision.run",
	"decisions:run": "decision.run",
	"decisions:evaluate": "decision.author",
	"decisions:admin": "decision.admin",
}


def rest_has_access(credential_scopes: list[str] | None, user: str, scope: str) -> bool:
	"""True when ``user`` holds the capability for ``scope`` and the credential carries it.

	``credential_scopes is None`` (session / full-authority token) leaves only the capability check.
	"""
	capability = REST_SCOPE_CAPABILITY.get(scope)
	if capability is None or not has_capability(user, capability):
		return False
	return credential_scopes is None or scope in credential_scopes


_ADMIN_ANSWER_FIELDS = ("backend_metadata", "raw", "raw_response")


def strip_admin_fields(result: dict) -> dict:
	"""A copy of a run result without the fields only ``decision.admin`` callers may see.

	Applied to stored responses on idempotent replay, so the caller's current scope decides
	what is returned, not the scope of the run that produced the response.
	"""
	import copy

	out = copy.deepcopy(result)
	response = out.get("response")
	if isinstance(response, dict):
		for key in _ADMIN_ANSWER_FIELDS:
			response.pop(key, None)
		answers = response.get("answers")
		if isinstance(answers, dict):
			for answer in answers.values():
				if isinstance(answer, dict):
					for key in _ADMIN_ANSWER_FIELDS:
						answer.pop(key, None)
	return out
