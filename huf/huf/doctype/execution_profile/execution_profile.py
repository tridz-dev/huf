# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document


class ExecutionProfile(Document):
	def validate(self):
		self._validate_isolation()
		# Resource limits must be positive; a zero/negative limit would make the
		# sandbox unusable or unbounded. Bounded above by the optional site
		# ceilings (``huf_profile_max_*`` in site config).
		for fieldname in (
			"max_wall_time_s",
			"max_cpu_seconds",
			"max_memory_mb",
			"max_output_bytes",
		):
			value = self.get(fieldname)
			if value is not None and value <= 0:
				frappe.throw(
					_("{0} must be a positive integer.").format(_(fieldname.replace("_", " ").title())),
					frappe.ValidationError,
				)
			ceiling = frappe.conf.get(f"huf_profile_{fieldname}")
			if value and ceiling and int(value) > int(ceiling):
				frappe.throw(
					_("{0} exceeds the site ceiling of {1}.").format(
						_(fieldname.replace("_", " ").title()), ceiling
					),
					frappe.ValidationError,
				)

	def _validate_isolation(self):
		from huf.ai.runtime import isolation

		self.isolation_tier = self.isolation_tier or isolation.DEFAULT_TIER.value
		self.provider = self.provider or isolation.DEFAULT_PROVIDER
		if self.isolation_tier not in isolation.TIER_VALUES:
			frappe.throw(_("Invalid isolation tier."), frappe.ValidationError)
		if self.provider not in isolation.PROVIDERS:
			frappe.throw(_("Invalid provider."), frappe.ValidationError)
		if not isolation.tier_allowed_for_provider(self.isolation_tier, self.provider):
			frappe.throw(
				_("Provider {0} cannot run an Untrusted profile.").format(self.provider),
				frappe.ValidationError,
			)
		if self.provider == "e2b":
			from huf.ai.runtime.providers import e2b

			try:
				e2b.validate_profile(self.get("provider_config"), self.network_policy)
			except e2b.ProviderError as exc:
				frappe.throw(_(str(exc)), frappe.ValidationError)
		raw = self.required_capabilities
		if raw and not isinstance(raw, list):
			try:
				ok = isinstance(json.loads(raw), list)
			except (TypeError, ValueError):
				ok = False
			if not ok:
				frappe.throw(_("Required Capabilities must be a JSON list."), frappe.ValidationError)
		for fieldname in ("max_concurrency", "deadline_s"):
			if (self.get(fieldname) or 0) < 0:
				frappe.throw(_("{0} cannot be negative.").format(fieldname), frappe.ValidationError)

	def has_permission(self, permission_type=None, verbose=False):
		from huf.permissions import has_capability
		user = frappe.session.user

		# System Manager always has full access (safety net).
		if "System Manager" in frappe.get_roles(user):
			return True

		# Strict capability checks for mutating actions.
		if permission_type == "create":
			return has_capability(user, "execution_profile.manage")

		if permission_type in ("write", "save"):
			return has_capability(user, "execution_profile.manage")

		if permission_type == "delete":
			return has_capability(user, "execution_profile.manage")

		# Read / access is allowed so profiles can be referenced (e.g. by Agents).
		return True
