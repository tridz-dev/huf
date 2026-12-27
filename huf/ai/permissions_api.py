"""
huf/ai/permissions_api.py

Whitelisted API endpoints for Huf user and role management.
All endpoints enforce capability checks before doing anything.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.permissions import (
	CAPABILITIES,
	DEFAULT_ROLE_CAPABILITIES,
	has_capability,
	get_user_huf_role,
	get_user_capabilities,
	_bust_cache,
)


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------


def require_capability(capability: str) -> None:
	"""Throw a PermissionError if the current user lacks *capability*."""
	if not has_capability(frappe.session.user, capability):
		frappe.throw(
			_("You don't have permission to perform this action."),
			frappe.PermissionError,
		)


def _require_all_capabilities(huf_role: str) -> None:
	"""Ensure the caller holds every capability in the target role."""
	target_caps = DEFAULT_ROLE_CAPABILITIES.get(huf_role, [])
	caller_user = frappe.session.user
	missing = [cap for cap in target_caps if not has_capability(caller_user, cap)]
	if missing:
		frappe.throw(
			_("You lack capabilities to assign this role: {0}").format(", ".join(missing)),
			frappe.PermissionError,
		)


def _is_bootstrap_caller() -> bool:
	"""Administrator/System Manager is the stated escape hatch for self-targeting
	lockouts (review item 11) — it sits above the Huf capability model."""
	return frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles(frappe.session.user)


def _guard_self_targeting(user: str) -> None:
	if user == frappe.session.user and not _is_bootstrap_caller():
		frappe.throw(
			_("You cannot change your own role. Ask a System Manager to make this change."),
			frappe.PermissionError,
		)


# ---------------------------------------------------------------------------
# User listing & management
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_users() -> list[dict]:
	"""
	Return all Huf User Role records with display-friendly fields.

	Requires: users.manage
	"""
	require_capability("users.manage")

	rows = frappe.get_all(
		"Huf User Role",
		fields=["user", "full_name", "huf_role", "enabled", "invited_by", "invited_on"],
		order_by="creation asc",
	)

	# Attach email separately (full_name is fetched, email is the user itself
	# for Frappe users whose name IS their email).
	for row in rows:
		row["email"] = row["user"]  # Frappe user name == email by convention

	return rows


@frappe.whitelist()
def invite_user(email: str, full_name: str, huf_role: str) -> dict:
	"""
	Create a Frappe user and assign a Huf role in one step.

	Steps:
	  1. Validate the caller has users.invite
	  2. Validate the requested huf_role exists
	  3. Create or reuse the Frappe User record
	  4. Create the Huf User Role record (which syncs the Frappe Has Role)

	Returns the created Huf User Role document.
	Requires: users.invite
	"""
	require_capability("users.invite")

	email = email.strip().lower()

	_guard_self_targeting(email)

	if not frappe.db.exists("Huf Role", huf_role):
		frappe.throw(_("Huf Role '{0}' does not exist.").format(huf_role))

	_require_all_capabilities(huf_role)

	# Create Frappe user if they don't exist yet.
	if not frappe.db.exists("User", email):
		user_doc = frappe.get_doc({
			"doctype": "User",
			"email": email,
			"first_name": full_name.split()[0] if full_name else email,
			"last_name": " ".join(full_name.split()[1:]) if full_name and len(full_name.split()) > 1 else "",
			"send_welcome_email": 0,
			"user_type": "System User",
		})
		# The invite picks the Huf role below; don't let the default grant pick one first.
		frappe.flags.huf_skip_default_roles = True
		try:
			user_doc.insert()
		finally:
			frappe.flags.huf_skip_default_roles = False

	# Create Huf User Role (controller syncs the Frappe role).
	if frappe.db.exists("Huf User Role", {"user": email}):
		frappe.throw(
			_("User '{0}' already has a Huf role. Use update_user_role to change it.").format(email)
		)

	doc = frappe.get_doc({
		"doctype": "Huf User Role",
		"user": email,
		"huf_role": huf_role,
		"enabled": 1,
		"invited_by": frappe.session.user,
		"invited_on": now_datetime(),
	})
	doc.insert()

	from huf.huf.doctype.huf_user_role.huf_user_role import ensure_default_huf_roles

	ensure_default_huf_roles(email)  # the gateway role every System User gets
	return doc.as_dict()


@frappe.whitelist()
def update_user_role(user: str, huf_role: str) -> dict:
	"""
	Change the Huf role of an existing Huf user.
	The controller will automatically sync the underlying Frappe role.

	Requires: users.manage
	"""
	require_capability("users.manage")

	_guard_self_targeting(user)

	if not frappe.db.exists("Huf Role", huf_role):
		frappe.throw(_("Huf Role '{0}' does not exist.").format(huf_role))

	if not frappe.db.exists("Huf User Role", {"user": user}):
		frappe.throw(_("User '{0}' has no Huf User Role record.").format(user))

	_require_all_capabilities(huf_role)

	name = frappe.db.get_value("Huf User Role", {"user": user}, "name")
	doc = frappe.get_doc("Huf User Role", name)
	doc.huf_role = huf_role
	doc.save()

	_bust_cache(user)
	return doc.as_dict()


@frappe.whitelist()
def set_user_enabled(user: str, enabled: int) -> dict:
	"""
	Enable or disable a user's Huf access.
	Disabling removes their Frappe role immediately (via the controller).

	Requires: users.manage
	"""
	require_capability("users.manage")

	if not frappe.db.exists("Huf User Role", {"user": user}):
		frappe.throw(_("User '{0}' has no Huf User Role record.").format(user))

	name = frappe.db.get_value("Huf User Role", {"user": user}, "name")
	doc = frappe.get_doc("Huf User Role", name)
	doc.enabled = int(enabled)
	doc.save()

	_bust_cache(user)
	return doc.as_dict()


# ---------------------------------------------------------------------------
# Role listing & management
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_huf_roles() -> list[dict]:
	"""
	Return all Huf Roles with their capability lists.

	Readable by anyone with users.manage or roles.manage.
	"""
	if not (has_capability(frappe.session.user, "users.manage") or
	        has_capability(frappe.session.user, "roles.manage")):
		require_capability("users.manage")  # will throw with a clear message

	roles = frappe.get_all(
		"Huf Role",
		fields=["role_name", "description", "is_system_role", "frappe_role"],
		order_by="creation asc",
	)

	for role in roles:
		cap_rows = frappe.get_all(
			"Huf Role Permission",
			filters={"parent": role["role_name"]},
			fields=["capability", "label"],
		)
		role["capabilities"] = [r.capability for r in cap_rows]

	return roles


@frappe.whitelist(methods=["POST"])
def create_service_user(name: str, huf_role: str, scopes: list | str | None = None, rate_limit_per_minute: int | None = None) -> dict:
	"""
	Create a service user with a Huf Role and one API key, in one call.

	``scopes`` limits what the key may do (default: the channel builder set). The key
	is returned once and cannot be read again. The caller must hold every capability of
	the role being assigned.
	``rate_limit_per_minute`` gives the key its own API budget (default 120 per minute).

	Returns {user, huf_role, api_key_id, api_key, scopes}.
	Requires: users.manage
	"""
	require_capability("users.manage")

	from huf.ai.service_access.service_users import create_service_user as _create

	return _create(name, huf_role, scopes, rate_limit_per_minute)


@frappe.whitelist()
def get_capabilities_catalogue() -> dict:
	"""
	Return the full capability catalogue as {capability: label}.

	Used by the Roles editor to present all available options.
	Requires: roles.manage
	"""
	require_capability("roles.manage")
	return CAPABILITIES


@frappe.whitelist()
def create_huf_role(role_name: str, description: str, capabilities: list) -> dict:
	"""
	Create a new custom Huf Role with the given capabilities.

	Requires: roles.manage
	"""
	require_capability("roles.manage")

	if frappe.db.exists("Huf Role", role_name):
		frappe.throw(_("A Huf Role named '{0}' already exists.").format(role_name))

	unknown = [c for c in capabilities if c not in CAPABILITIES]
	if unknown:
		frappe.throw(_("Unknown capabilities: {0}").format(", ".join(unknown)))

	doc = frappe.get_doc({
		"doctype": "Huf Role",
		"role_name": role_name,
		"description": description,
		"is_system_role": 0,
	})
	for cap in capabilities:
		doc.append("permissions", {"capability": cap})

	doc.insert()
	return doc.as_dict()


@frappe.whitelist()
def update_huf_role(role_name: str, capabilities: list, description: str = None) -> dict:
	"""
	Replace the capability set of an existing Huf Role.
	System roles can have capabilities updated but not deleted.

	Requires: roles.manage
	"""
	require_capability("roles.manage")

	if not frappe.db.exists("Huf Role", role_name):
		frappe.throw(_("Huf Role '{0}' does not exist.").format(role_name))

	unknown = [c for c in capabilities if c not in CAPABILITIES]
	if unknown:
		frappe.throw(_("Unknown capabilities: {0}").format(", ".join(unknown)))

	doc = frappe.get_doc("Huf Role", role_name)

	if description is not None:
		doc.description = description

	doc.set("permissions", [])
	for cap in capabilities:
		doc.append("permissions", {"capability": cap})

	doc.save()
	return doc.as_dict()
