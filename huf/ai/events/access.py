# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Who may see an event. Each event is filtered by read access to what it is about.

Integration managers (and admins) see every event. Everyone else sees an event only when they may read its gateway or its
flow, and never a template or config event. The decisions are cached per request, so a long list asks once per gateway.
"""

from __future__ import annotations

import frappe

from huf.ai.events.types import domain_of


class Viewer:
	def __init__(self, user: str):
		from huf.permissions import has_capability

		self.user = user
		self.all = user == "Administrator" or bool(
			{"System Manager", "Huf Admin", "Huf Manager"} & set(frappe.get_roles(user))
			or has_capability(user, "system.integrations.manage")
		)
		self._flows_ok = None
		self._cache: dict[tuple, bool] = {}

	def _may_read(self, doctype: str, name) -> bool:
		"""A subject that no longer exists (a deleted flow or gateway) cannot be read: its events are skipped, not an error."""
		try:
			return bool(frappe.has_permission(doctype, "read", doc=name, user=self.user))
		except frappe.DoesNotExistError:
			return False

	def _gateway(self, name) -> bool:
		key = ("gateway", name)
		if key not in self._cache:
			self._cache[key] = bool(name) and self._may_read("Gateway", name)
		return self._cache[key]

	def _flow(self, name) -> bool:
		key = ("flow", name)
		if key not in self._cache:
			if self._flows_ok is None:
				from huf.permissions import has_capability

				self._flows_ok = has_capability(self.user, "flows.use")
			ok = bool(name) and (self._flows_ok or self._may_read("Flow Definition", name))
			self._cache[key] = bool(ok)
		return self._cache[key]

	def can_see(self, row) -> bool:
		if self.all:
			return True
		domain = domain_of(row.get("event_type") or "")
		if domain == "gateway":
			return self._gateway(row.get("gateway"))
		if domain == "flow":
			return self._flow(row.get("flow"))
		return False
