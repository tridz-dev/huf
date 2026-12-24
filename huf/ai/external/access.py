"""Who may use Huf over MCP: the same rule as Frappe's own MCP server.

The owner of the credential needs desk access (the automatic ``Desk User`` role) or, where Frappe has
the setting, a role listed under System Settings > Additional MCP Roles.
"""

from __future__ import annotations

import frappe
from frappe.permissions import SYSTEM_USER_ROLE

REFUSED = "Your roles do not allow MCP access"


def may_use_mcp(user: str) -> bool:
	roles = set(frappe.get_roles(user))
	try:
		from frappe.mcp.access import allows
	except ImportError:  # Frappe without an MCP server
		return SYSTEM_USER_ROLE in roles
	return allows(roles)
