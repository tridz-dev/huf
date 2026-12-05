"""Fixture helper: a second fake deployment for a Decision Model, so Compare has two to pick from."""

from __future__ import annotations

import frappe


def ensure_second_fake_deployment(decision_model: str, *, label: str = "B") -> dict[str, str]:
	"""Create (or reuse) provider, AI model and an enabled deployment named "<label> Fake".

	The deployment is a plain non-default sibling of the model's first deployment, so a
	pinned run resolves to it and its Decision Call records a different deployment name.
	Returns the names of the created documents.
	"""
	key = f"{decision_model}-{label}".lower()
	provider_name = f"FakeProvider{label}{decision_model}".replace("-", "")
	if not frappe.db.exists("AI Provider", provider_name):
		frappe.get_doc(
			{
				"doctype": "AI Provider",
				"provider_name": provider_name,
				"provider_brand": "other",
				"api_base_url": "http://localhost",
				"api_key": "fixture-key",
				"is_local_llm": 1,
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("AI Model", key):
		frappe.get_doc(
			{"doctype": "AI Model", "model_name": key, "provider": provider_name, "modalities": "Decision"}
		).insert(ignore_permissions=True)
	deployment = frappe.db.get_value(
		"Decision Deployment", {"decision_model": decision_model, "provider": provider_name}, "name"
	)
	if not deployment:
		deployment = (
			frappe.get_doc(
				{
					"doctype": "Decision Deployment",
					"deployment_key": f"dep-{key}",
					"deployment_name": f"{label} Fake",
					"decision_model": decision_model,
					"ai_model": key,
					"provider": provider_name,
					"provider_model_id": key,
					"wire_protocol": "systemone",
					"priority": 20,
					"enabled": 1,
					"is_default_for_model": 0,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
	return {"provider": provider_name, "ai_model": key, "deployment": deployment}


def remove_second_fake_deployment(names: dict[str, str]) -> None:
	frappe.delete_doc("Decision Deployment", names["deployment"], ignore_permissions=True, ignore_missing=True, force=True)
	frappe.delete_doc("AI Model", names["ai_model"], ignore_permissions=True, ignore_missing=True, force=True)
	frappe.delete_doc("AI Provider", names["provider"], ignore_permissions=True, ignore_missing=True, force=True)
