# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.runtime.queues import valid_queue_name

PRIORITY_SUFFIX = {"Normal": "", "High": "-high", "Low": "-low"}


class RuntimePool(Document):
	def validate(self):
		suffix = PRIORITY_SUFFIX.get(self.priority or "Normal", "")
		if not valid_queue_name((self.queue_name or "") + suffix):
			frappe.throw(
				_("Queue Name must be 1-40 chars of a-z, 0-9 and '-' (including the priority suffix)."),
				frappe.ValidationError,
			)
		for fieldname in ("max_concurrency", "default_deadline_s", "retry_count"):
			if (self.get(fieldname) or 0) < 0:
				frappe.throw(_("{0} cannot be negative.").format(fieldname), frappe.ValidationError)
		self._validate_json("tenant_quota", dict)
		self._validate_json("autoscaling_hint", dict)
		quota = _as_dict(self.tenant_quota)
		per_user = quota.get("per_user")
		roles = quota.get("roles") or {}
		if per_user is not None and not _nonneg_int(per_user):
			frappe.throw(_("tenant_quota.per_user must be a non-negative integer."), frappe.ValidationError)
		if not isinstance(roles, dict) or not all(_nonneg_int(v) for v in roles.values()):
			frappe.throw(_("tenant_quota.roles must map role names to non-negative integers."), frappe.ValidationError)
		seen = set()
		for row in self.required_capabilities or []:
			if row.capability in seen:
				frappe.throw(_("Duplicate capability {0}.").format(row.capability), frappe.ValidationError)
			seen.add(row.capability)

	def _validate_json(self, fieldname, kind):
		raw = self.get(fieldname)
		if raw in (None, ""):
			return
		value = _parse(raw)
		if not isinstance(value, kind):
			frappe.throw(_("{0} must be a JSON object.").format(fieldname), frappe.ValidationError)

	def has_permission(self, permission_type=None, verbose=False):
		from huf.permissions import has_capability

		user = frappe.session.user
		if "System Manager" in frappe.get_roles(user):
			return True
		if permission_type in ("create", "write", "save", "delete"):
			return has_capability(user, "runtime_pool.manage")
		return True  # read: pools are referenced by Agents


def _nonneg_int(v) -> bool:
	return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _parse(raw):
	if isinstance(raw, str):
		try:
			return json.loads(raw)
		except ValueError:
			return None
	return raw


def _as_dict(raw) -> dict:
	v = _parse(raw)
	return v if isinstance(v, dict) else {}
