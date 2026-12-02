"""LiteLLM model id for an embedding model, derived from the AI Provider brand.

A bare name such as ``gemini-embedding-001`` makes LiteLLM guess the route (it picks
Vertex AI, which needs ADC, not the provider key). Chat solves this in
``_normalize_model_name``; embeddings reuse it so both resolve identically.
"""

# Brands whose APIs have no embeddings endpoint at all.
NO_EMBEDDING_BRANDS = {"anthropic"}

# Brands _normalize_model_name does not know: route by the brand itself, never by the provider's display name.
_BRAND_ROUTES = {"voyage": "voyage", "jina": "jina_ai", "together": "together_ai", "azure": "azure"}


class EmbeddingModelError(ValueError):
	"""The provider cannot serve embeddings."""


def _is_openrouter(provider_name: str | None, brand: str | None) -> bool:
	return (brand or provider_name or "").lower() == "openrouter"


def effective_embedding_model(model: str | None, provider_name: str | None, brand: str | None) -> str | None:
	"""Return the LiteLLM id. Idempotent: an id that already has a route prefix is kept."""
	if not model or (not provider_name and not brand):
		return model
	key = (brand or provider_name or "").lower()
	if key in NO_EMBEDDING_BRANDS:
		raise EmbeddingModelError(
			"Anthropic has no embedding models. Pick an embedding model from another AI provider."
		)
	if _is_openrouter(provider_name, brand):
		return model if model.startswith("openrouter/") else f"openrouter/{model}"
	if "/" in model:
		return model
	if brand and brand.lower() in _BRAND_ROUTES:
		return f"{_BRAND_ROUTES[brand.lower()]}/{model}"
	from huf.ai.providers.litellm import _normalize_model_name

	effective = _normalize_model_name(model, provider_name or brand or "", brand=brand)
	# Embeddings use the plain ollama route; _normalize_model_name returns the chat route.
	if effective.startswith("ollama_chat/"):
		effective = "ollama/" + effective[len("ollama_chat/") :]
	return effective
