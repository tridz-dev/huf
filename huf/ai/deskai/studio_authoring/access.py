"""Read-only access check for a Studio app built from an approved plan.

The DocTypes come from the plan stored server side at draft confirmation (the same private
"Huf Studio Action Spec" DocType as generic actions), never from the client.
"""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.api_support import require_permission

from huf.ai.deskai.studio_authoring.generic_actions import SPEC_DOCTYPE, _spec_name

ACCESS_ACTION = "__access__"
_GENERIC_ROLES = {"All", "Guest", "Administrator", "System Manager", "Desk User", "Website Manager"}


def store_access(app: str, plan: dict[str, Any], *, merge: bool = False) -> None:
	"""Persist the plan's bound DocTypes (and its role when it names one) for an app, inside the approval transaction.

	merge=True (pages added to an existing app) keeps the DocTypes and role already stored and adds the plan's.
	"""
	key = _spec_name(app, ACCESS_ACTION)
	previous = (_stored(app) or {}) if merge else {}
	if frappe.db.exists(SPEC_DOCTYPE, key):
		frappe.delete_doc(SPEC_DOCTYPE, key, ignore_permissions=True, force=True)
	doctypes = sorted({*previous.get("doctypes", []), *(binding["doctype"] for binding in plan.get("bindings", []))})
	spec = {"doctypes": doctypes}
	if isinstance(previous.get("role"), str):
		spec["role"] = previous["role"]
	if isinstance(plan["app"].get("role"), str):
		spec["role"] = plan["app"]["role"]
	frappe.get_doc({
		"doctype": SPEC_DOCTYPE, "spec_key": key, "app": app, "action": ACCESS_ACTION,
		"app_creation": str(frappe.db.get_value("Studio App", app, "creation")), "spec": json.dumps(spec, sort_keys=True),
	}).insert(ignore_permissions=True)


def _stored(app: Any) -> dict[str, Any] | None:
	if not isinstance(app, str) or not app:
		return None
	created = frappe.db.get_value("Studio App", app, "creation")
	row = frappe.db.get_value(SPEC_DOCTYPE, _spec_name(app, ACCESS_ACTION), ["spec", "app_creation"], as_dict=True)
	if not row or created is None or str(created) != row["app_creation"]:
		return None
	return json.loads(row["spec"])


def _role_hint(spec: dict[str, Any], missing: list[str]) -> str | None:
	if spec.get("role"):
		return spec["role"]
	try:
		from frappe.permissions import get_doctype_roles

		roles = [r for r in get_doctype_roles(missing[0], "read") if r not in _GENERIC_ROLES]
	except Exception:  # noqa: BLE001 - a hint only
		return None
	return sorted(roles)[0] if roles else None


@frappe.whitelist(methods=["GET", "POST"])
def app_access(app: str | None = None):
	"""{can_read, missing_role_hint, guest}: can this user read the DocTypes the app's plan binds. Read-only.

	Not guest-callable: Frappe rejects an anonymous call before this runs, and Studio's page access
	already stops guests, so the endpoint only answers for logged-in users.
	"""
	require_permission(frappe.session.user != "Guest", "Log in to check app access")
	spec = _stored(app)
	if spec is None:
		# Not a plan-built app: nothing to gate here (guests are still stopped by Studio's page access).
		return {"can_read": True, "missing_role_hint": None, "guest": False}
	guest = frappe.session.user == "Guest"
	missing = [d for d in spec["doctypes"] if guest or not frappe.has_permission(d, "read")]
	if not missing:
		return {"can_read": True, "missing_role_hint": None, "guest": False}
	return {"can_read": False, "missing_role_hint": None if guest else _role_hint(spec, missing), "guest": guest}
