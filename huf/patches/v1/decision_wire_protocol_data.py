"""wire_protocol became a free transport id (validated by the registry) instead of a Select.

Data-only and idempotent: blank values become ``systemone`` and the seeded Jev 1.13 model is
tagged with its catalog key. No network access.
"""

from __future__ import annotations

import frappe

SEEDED_MODEL_KEY = "jev-1-13"
SEEDED_CATALOG_KEY = "opencode-zen/jev-1.13"


def execute():
	if frappe.db.exists("DocType", "Decision Deployment") and frappe.db.has_column("Decision Deployment", "wire_protocol"):
		frappe.db.sql(
			"UPDATE `tabDecision Deployment` SET wire_protocol = 'systemone' "
			"WHERE wire_protocol IS NULL OR wire_protocol = ''"
		)
	if not frappe.db.exists("DocType", "Decision Model") or not frappe.db.has_column("Decision Model", "catalog_key"):
		return
	name = frappe.db.get_value("Decision Model", {"model_key": SEEDED_MODEL_KEY}, "name")
	if name:
		frappe.db.set_value(
			"Decision Model", name, {"source": "builtin", "catalog_key": SEEDED_CATALOG_KEY}, update_modified=False
		)
