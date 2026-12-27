"""Roles that may be a gateway's ``execution_user``.

``Huf Gateway User`` (the plain runner role) and ``Channel Builder Service`` (the service preset, which holds
``agent.use``), so one service user can both build a channel and run its gateways. A site can add more roles with
the ``huf_gateway_execution_roles`` hook; the built-in ones are always allowed.
"""

from __future__ import annotations

import frappe

DEFAULT_EXECUTION_ROLES = ("Huf Gateway User", "Channel Builder Service")


def execution_roles() -> list[str]:
	hooked = frappe.get_hooks("huf_gateway_execution_roles") or []
	return list(dict.fromkeys([*DEFAULT_EXECUTION_ROLES, *hooked]))
