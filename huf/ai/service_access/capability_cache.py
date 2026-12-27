"""Keep the per-user capability cache (``huf.permissions.get_user_capabilities``) honest.

The cache lives 300 s. Anything that changes who holds which capability must drop the affected entries at once,
or a gateway event can be Unrouted ("owner lost the publish capability") for minutes after a role update.
These are doc-event handlers (see ``hooks.py``); the cache itself stays in ``huf.permissions``.
"""

import frappe

from huf.permissions import _CACHE_KEY_PREFIX, _bust_cache


def bust_user(doc, method=None) -> None:
	"""User saved or deleted: that user's capabilities may have changed."""
	name = getattr(doc, "name", None)
	if name:
		_bust_cache(name)


def bust_has_role_user(doc, method=None) -> None:
	"""A Frappe role was granted to or taken from a user (``Has Role`` row on a User)."""
	if getattr(doc, "parenttype", None) == "User" and doc.parent:
		_bust_cache(doc.parent)


def bust_all(doc=None, method=None) -> None:
	"""A Huf Role (or its capability rows) changed: every user, including holders of the native Frappe role only."""
	frappe.cache().delete_keys(f"{_CACHE_KEY_PREFIX}::*")
