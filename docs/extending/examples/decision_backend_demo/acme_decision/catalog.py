"""Catalog entries for Acme Judge. Plain dicts; no key or price is stored here."""

_CAPS = {
	"supports_select": True,
	"supports_judge": True,
	"supports_score": False,
	"supports_parallel_questions": True,
	"supports_probabilities": False,
	"supports_confidence": False,
}


def entries():
	"""A model that needs its own adapter (code): see backends/acme.py."""
	return [
		{
			"key": "acme/acme-judge",
			"label": "Acme Judge",
			"vendor": "Acme",
			"family": "Acme Judge",
			"adapter_id": "acme_judge",
			"wire_protocol": "systemone",
			"default_base_url": None,
			"endpoint_path": "/v1/systemone",
			"provider_model_id": "acme-judge-1",
			"capabilities": dict(_CAPS),
			"pricing": None,
			"docs_url": None,
			"needs": ["api_key", "base_url"],
			"verification": "unverified",
		}
	]


def catalog_only_entries():
	"""Models on a wire Huf already speaks: data only, no adapter code.

	Both reuse the built-in ``jev_system_one`` / ``openai_decisions`` pairings.
	"""
	return [
		{
			"key": "cloudflare/clef-next",
			"label": "Cloudflare Clef Next",
			"vendor": "Cloudflare",
			"family": "Clef",
			"adapter_id": "jev_system_one",
			"wire_protocol": "systemone",
			"default_base_url": None,
			"endpoint_path": "/v1/systemone",
			"provider_model_id": "clef-next",
			"capabilities": {**_CAPS, "supports_score": True, "supports_probabilities": True, "supports_confidence": True},
			"needs": ["api_key", "base_url"],
			"verification": "unverified",
		},
		{
			"key": "openai/gpt-6-luna-mini",
			"label": "OpenAI GPT-6 Luna Mini Decisions",
			"vendor": "OpenAI",
			"family": "GPT-6 Luna",
			"adapter_id": "jev_system_one",
			"wire_protocol": "openai_decisions",
			"default_base_url": "https://api.openai.com",
			"endpoint_path": "/v1/decisions",
			"provider_model_id": "gpt-6-luna-mini",
			"capabilities": {**_CAPS, "supports_score": True},
			"needs": ["api_key"],
			"verification": "unverified",
		},
	]
