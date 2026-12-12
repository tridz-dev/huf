"""Default model for the seeded sample policies.

Seeded policies must be runnable through the REST API, which cannot pass a model, so they
carry the seeded Jev model as ``default_model`` whenever that model exists. Existing
values are never overwritten, and a site without the seeded model is left untouched.
"""

from __future__ import annotations

SEEDED_MODEL_KEY = "jev-1-13"
SEEDED_POLICY_NAMES = ("demo-route-ticket", "Support Urgency")


def seeded_default_model() -> str | None:
	"""The seeded Jev Decision Model name, or None when the doctype or row is absent."""
	import frappe

	if not frappe.db.exists("DocType", "Decision Model"):
		return None
	if not frappe.db.exists("Decision Model", SEEDED_MODEL_KEY):
		return None
	return SEEDED_MODEL_KEY


def fill_seeded_policy_default_model() -> list[str]:
	"""Set ``default_model`` on seeded policies that have none. Returns the names changed."""
	import frappe

	model = seeded_default_model()
	if not model or not frappe.db.exists("DocType", "Decision Policy"):
		return []
	changed = []
	for policy_name in SEEDED_POLICY_NAMES:
		row = frappe.db.get_value(
			"Decision Policy", {"policy_name": policy_name}, ["name", "default_model"], as_dict=True
		)
		if row and not row.default_model:
			frappe.db.set_value("Decision Policy", row.name, "default_model", model, update_modified=False)
			changed.append(row.name)
	return changed
