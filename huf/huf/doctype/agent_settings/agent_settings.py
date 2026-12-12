# Copyright (c) 2025, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.cost_calculator.price_source import GLOBAL_CHOICES


class AgentSettings(Document):
	def validate(self):
		source = self.get("default_price_source") or "Automatic"
		if source not in GLOBAL_CHOICES:
			frappe.throw(
				_("Default price source must be one of: {0}.").format(", ".join(GLOBAL_CHOICES))
			)
		self.default_price_source = source

	def on_update(self):
		# The global default feeds every model that inherits; clear cached lookups after commit.
		from huf.ai.cost_calculator.lookup import invalidate_price_caches_after_commit

		invalidate_price_caches_after_commit()


@frappe.whitelist()
def get_global_price_settings() -> dict:
	"""The global default price source, providers that override it, and model counts."""
	frappe.has_permission("Agent Settings", "read", throw=True)
	from huf.ai.cost_calculator import price_source as ps

	default = ps.get_global_setting()
	providers = frappe.get_list("AI Provider", fields=["name", "price_source"], limit_page_length=0)
	overriding = [
		{"name": p["name"], "setting": p["price_source"]}
		for p in providers
		if p.get("price_source") in ps.GLOBAL_CHOICES
	]
	provider_setting = {p["name"]: p.get("price_source") for p in providers}
	models = frappe.get_list(
		"AI Model", fields=["provider", "price_source", "use_custom_pricing"], limit_page_length=0
	)
	counts = {"models": len(models), "global": 0, "provider": 0, "model": 0, "custom": 0}
	for m in models:
		info = ps.resolve_from_settings(
			m.get("price_source"), provider_setting.get(m.get("provider")), default,
			custom=bool(m.get("use_custom_pricing")),
		)
		if info["effective"] == ps.CUSTOM:
			counts["custom"] += 1
		else:
			counts[info["level"]] += 1
	return {"default": default, "choices": list(ps.GLOBAL_CHOICES), "providers": overriding, "counts": counts}


@frappe.whitelist(methods=["POST"])
def set_global_price_source(source: str) -> dict:
	"""Change the global default price source. System Manager only; applies to future runs."""
	frappe.only_for("System Manager")
	doc = frappe.get_doc("Agent Settings")
	doc.default_price_source = source
	doc.save()
	return get_global_price_settings()
