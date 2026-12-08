"""Declare probabilities and confidence on the seeded Jev family and deployment.

Live OpenCode Zen (jev-1.13-free) answers carry `confidence` and `probabilities`; the
Decision Runtime rejects such answers (INVALID_RESPONSE) unless the family default
capabilities and the deployment flags both allow them. Sites seeded before this fix
have neither. Only rows still carrying the seeded defaults are touched.
"""

import json

import frappe

FAMILY_KEY = "jev"
DEPLOYMENT_KEY = "jev-1-13-opencode-zen"


def execute():
	if frappe.db.exists("DocType", "Decision Model Family") and frappe.db.exists("Decision Model Family", FAMILY_KEY):
		raw = frappe.db.get_value("Decision Model Family", FAMILY_KEY, "default_capabilities_json")
		if not raw:
			frappe.db.set_value(
				"Decision Model Family",
				FAMILY_KEY,
				"default_capabilities_json",
				json.dumps({"parallel_questions": True, "probabilities": True, "confidence": True}),
				update_modified=False,
			)
	if frappe.db.exists("DocType", "Decision Deployment") and frappe.db.exists("Decision Deployment", DEPLOYMENT_KEY):
		flags = frappe.db.get_value(
			"Decision Deployment", DEPLOYMENT_KEY, ["supports_probabilities", "supports_confidence"], as_dict=True
		)
		if not flags.supports_probabilities and not flags.supports_confidence:
			frappe.db.set_value(
				"Decision Deployment",
				DEPLOYMENT_KEY,
				{"supports_probabilities": 1, "supports_confidence": 1},
				update_modified=False,
			)
