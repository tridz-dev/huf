"""GET /identity/users/{user}: whether a user is enabled, and which of their readable roles they hold.

An app that signs people in with Frappe (OAuth) has to notice a removed role or a disabled user while the session lives.
Re-reading userinfo needs each person's refresh token, a full user credential. This endpoint lets the app's own service
key answer the same question instead, and nothing more:

* scope ``identity:read`` on the key and capability ``users.read_roles`` on its user. Both are opt-in: the
  ``Huf Identity Reader`` preset holds the capability and its keys default to that one scope (``service_users``);
* only roles the site lists in the site config ``huf_identity_readable_roles`` are ever returned: exact role names, or
  prefixes ending in ``*`` (``"WhatFlow *"``). Which roles an app reads is the site's choice; with an empty list the
  endpoint refuses rather than report "no roles", which an app would take for "signed out".
"""

from __future__ import annotations

import frappe

from huf.api.v1.context import RequestContext
from huf.api.v1.errors import AuthorizationError, NotFoundError, ValidationError
from huf.api.v1.scopes import require_scope
from huf.permissions import has_capability

CAPABILITY = "users.read_roles"
CONFIG_KEY = "huf_identity_readable_roles"
MIN_PREFIX = 3
NEVER_READABLE = frozenset({"All", "Guest", "Administrator"})


def readable_patterns() -> tuple[frozenset[str], tuple[str, ...]]:
	"""``(exact names, prefixes)`` from the site config; entries that are not text, or too short a prefix, are ignored."""
	raw = frappe.conf.get(CONFIG_KEY) or []
	if isinstance(raw, str):
		raw = [part for part in raw.split(",")]
	exact, prefixes = set(), []
	for entry in raw if isinstance(raw, list) else []:
		if not isinstance(entry, str) or not entry.strip():
			continue
		entry = entry.strip()
		if entry.endswith("*"):
			stem = entry[:-1]
			if len(stem.strip()) >= MIN_PREFIX:
				prefixes.append(stem)
		elif entry not in NEVER_READABLE:
			exact.add(entry)
	return frozenset(exact), tuple(prefixes)


def is_readable(role: str, exact: frozenset[str], prefixes: tuple[str, ...]) -> bool:
	return role not in NEVER_READABLE and (role in exact or any(role.startswith(p) for p in prefixes))


def user_roles(user: str) -> dict:
	"""``{user, enabled, roles}`` for one User (name or email). Raises NotFoundError / ValidationError."""
	exact, prefixes = readable_patterns()
	if not exact and not prefixes:
		raise ValidationError(f"This site lets no roles be read: set the site config '{CONFIG_KEY}'.")
	name = user if frappe.db.exists("User", user) else frappe.db.get_value("User", {"email": user}, "name")
	if not name:
		raise NotFoundError("User not found.")
	roles = frappe.get_all("Has Role", filters={"parent": name, "parenttype": "User"}, pluck="role")
	readable = sorted({r for r in roles if is_readable(r, exact, prefixes)})
	return {"user": name, "enabled": bool(frappe.db.get_value("User", name, "enabled")), "roles": readable}


def handle_user_roles(context: RequestContext, user: str) -> dict:
	"""GET /identity/users/{user} - the user's enabled flag and readable roles."""
	require_scope(context, "identity:read")
	if not has_capability(context.user, CAPABILITY):
		raise AuthorizationError(f"Reading users' roles needs the '{CAPABILITY}' capability.")
	return user_roles(str(user or "").strip())
