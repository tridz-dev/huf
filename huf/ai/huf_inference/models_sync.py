"""Sync the HUF Inference gateway catalogue (GET /v1/models) into AI Model rows."""

from __future__ import annotations

import frappe

PROVIDER = "HUF Inference"
# AI Model is named by model_name, so a gateway id that another provider already owns (for example
# OpenRouter's "openai/gpt-6-luna") is stored as CLASH_PREFIX + id. The prefix never reaches the gateway.
CLASH_PREFIX = "huf-inference/"


def gateway_id(model_name: str) -> str:
	"""The id the gateway knows a stored model_name by."""
	return model_name[len(CLASH_PREFIX) :] if model_name.startswith(CLASH_PREFIX) else model_name
_PRICE_FIELDS = {
	"input": "input_cost_per_1m_tokens",
	"output": "output_cost_per_1m_tokens",
	"cached_input": "cached_input_cost_per_1m_tokens",
	"cache_write": "cached_input_write_cost_per_1m_tokens",
}


def _values(item: dict) -> dict:
	"""AI Model field values for one /v1/models item (customer prices as custom pricing)."""
	pricing = item.get("pricing") or {}
	values = {
		"modalities": "Text",
		"price_source": "Custom",
		"use_custom_pricing": 1,
		"context_window": item.get("context_window") or 0,
		"max_output_tokens": item.get("max_output_tokens") or 0,
		"supports_reasoning": 1 if "reasoning" in (item.get("capabilities") or []) else 0,
	}
	for key, field in _PRICE_FIELDS.items():
		values[field] = float(pricing.get(key) or 0)
	return values


def sync_models(client, provider: str = PROVIDER) -> dict:
	"""Upsert one AI Model per active upstream model; disable ones gone upstream; never delete.

	A model that reappears upstream is re-enabled. Ids that clash with another provider's model are skipped. Idempotent.
	"""
	upstream = {
		m["id"]: m for m in client.list_models() if m.get("id") and m.get("status", "active") != "disabled"
	}
	existing = {
		gateway_id(r.model_name): r
		for r in frappe.get_all(
			"AI Model",
			filters={"provider": provider},
			fields=["name", "model_name", "disabled", *_values({}).keys()],
			limit_page_length=0,
		)
	}
	result = {"created": [], "updated": [], "disabled": [], "enabled": [], "skipped": []}

	for model_id, item in upstream.items():
		values = _values(item)
		row = existing.get(model_id)
		if row is None:
			# AI Model is named by model_name, so an id already owned by another provider
			# (for example "openai/gpt-5" under OpenRouter) cannot be created again.
			stored = CLASH_PREFIX + model_id if frappe.db.exists("AI Model", model_id) else model_id
			if stored != model_id and frappe.db.exists("AI Model", stored):
				result["skipped"].append(model_id)
				continue
			doc = frappe.new_doc("AI Model")
			doc.update({"model_name": stored, "provider": provider, "disabled": 0, **values})
			doc.insert(ignore_permissions=True)
			result["created"].append(model_id)
		elif row.disabled:
			_save(row.name, {"disabled": 0, **values})
			result["enabled"].append(model_id)
		elif any(row.get(k) != v for k, v in values.items()):
			_save(row.name, values)
			result["updated"].append(model_id)

	for model_id, row in existing.items():
		if model_id not in upstream and not row.disabled:
			frappe.db.set_value("AI Model", row.name, "disabled", 1)
			result["disabled"].append(model_id)
	return result


def _save(name: str, values: dict) -> None:
	doc = frappe.get_doc("AI Model", name)
	doc.update(values)
	doc.save(ignore_permissions=True)
