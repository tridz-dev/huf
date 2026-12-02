"""Embedding models the Smart search choice can offer: only providers that are actually set up."""

import frappe
from frappe import _
from frappe.utils.password import get_decrypted_password

MAX_ROWS = 2000


def _is_set_up(provider: dict) -> bool:
	"""A hosted provider needs an API key; a local one needs a base URL."""
	if provider.get("is_local_llm"):
		return bool(provider.get("api_base_url") or provider.get("url"))
	return bool(get_decrypted_password("AI Provider", provider["name"], "api_key", raise_exception=False))


@frappe.whitelist()
def get_embedding_options() -> dict:
	"""``{providers: [{name, label}], models: [{model_name, provider}]}`` limited to set-up providers."""
	if not frappe.has_permission("AI Provider", "read"):
		frappe.throw(_("Not permitted to read AI providers"), frappe.PermissionError)
	providers = [
		p
		for p in frappe.get_list(
			"AI Provider",
			fields=["name", "provider_name", "provider_brand", "is_local_llm", "api_base_url", "url"],
			limit_page_length=MAX_ROWS,
		)
		if _is_set_up(p)
	]
	names = [p["name"] for p in providers]
	models = (
		frappe.get_list(
			"AI Model",
			filters={"provider": ["in", names]},
			fields=["model_name", "provider"],
			order_by="provider asc, model_name asc",
			limit_page_length=MAX_ROWS,
		)
		if names
		else []
	)
	from huf.ai.knowledge.embedding_model_id import effective_embedding_model

	from huf.ai.knowledge.embedding_model_id import EmbeddingModelError

	by_name = {p["name"]: p for p in providers}
	usable = []
	for m in models:
		p = by_name.get(m["provider"]) or {}
		try:
			m["model_id"] = effective_embedding_model(
				m["model_name"], p.get("provider_name"), p.get("provider_brand")
			)
		except EmbeddingModelError:
			continue  # e.g. Anthropic: no embeddings, so never offered
		usable.append(m)
	models = usable
	return {
		"providers": [{"name": p["name"], "label": p.get("provider_name") or p["name"]} for p in providers],
		"models": models,
	}
