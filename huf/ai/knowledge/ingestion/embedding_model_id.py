"""LiteLLM model id for an embedding model, derived from the AI Provider brand.

A bare name such as ``gemini-embedding-001`` makes LiteLLM guess the route (it picks
Vertex AI, which needs ADC, not the provider key). Chat solves this in
``_normalize_model_name``; embeddings reuse it so both resolve identically.
"""

# Brands whose APIs have no embeddings endpoint at all.
NO_EMBEDDING_BRANDS = {"anthropic"}

# Brands _normalize_model_name does not know: route by the brand itself, never by the provider's display name.
_BRAND_ROUTES = {"voyage": "voyage", "jina": "jina_ai", "together": "together_ai", "azure": "azure"}


# First segments LiteLLM understands as a route. Any other first segment ('BAAI' in 'BAAI/bge-m3') is part of the
# model name, so the provider route is added in front of it.
KNOWN_ROUTES = frozenset(
	"openai gemini azure azure_ai cohere voyage ollama ollama_chat huggingface vertex_ai bedrock mistral jina_ai "
	"together_ai openrouter anthropic deepseek xai groq fireworks_ai nvidia_nim perplexity dashscope moonshot "
	"hosted_vllm lm_studio infinity watsonx sagemaker databricks deepinfra nebius github cloudflare "
	"voyage-ai text-completion-openai custom_openai openai_like".split()
)
# Routes served by a local server without any key: the site-config Ollama fallback keeps working.
LOCAL_ROUTES = frozenset({"ollama", "ollama_chat"})
# Env var holding the key LiteLLM reads for a route when no AI Provider is chosen.
_ROUTE_ENV = {
	"openai": "OPENAI_API_KEY",
	"gemini": "GEMINI_API_KEY",
	"cohere": "COHERE_API_KEY",
	"voyage": "VOYAGE_API_KEY",
	"mistral": "MISTRAL_API_KEY",
	"jina_ai": "JINA_AI_API_KEY",
	"together_ai": "TOGETHERAI_API_KEY",
	"openrouter": "OPENROUTER_API_KEY",
}


def needs_provider(model: str | None) -> bool:
	"""True when a model is set without an AI provider and LiteLLM would have to guess the route.

	Only an explicit known route plus a configured key (env) is trusted without a provider."""
	import os

	if not model:
		return False
	route = model.split("/", 1)[0].lower() if "/" in model else ""
	if route in LOCAL_ROUTES:
		return False  # a local server needs no key (base URL from ollama_api_base or the default)
	env = _ROUTE_ENV.get(route)
	return not (env and os.environ.get(env))


def has_known_route(model: str) -> bool:
	return "/" in model and model.split("/", 1)[0].lower() in KNOWN_ROUTES


NO_PROVIDER_MESSAGE = "Choose an AI provider for this embedding model."


class EmbeddingModelError(ValueError):
	"""The provider cannot serve embeddings."""


def _is_openrouter(provider_name: str | None, brand: str | None) -> bool:
	return (brand or provider_name or "").lower() == "openrouter"


def effective_embedding_model(
	model: str | None, provider_name: str | None, brand: str | None, api_base: str | None = None
) -> str | None:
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
	if has_known_route(model):
		return model
	if brand and brand.lower() in _BRAND_ROUTES:
		return f"{_BRAND_ROUTES[brand.lower()]}/{model}"
	from huf.ai.providers.litellm import _normalize_model_name

	# 'BAAI/bge-m3' is a model name, not a route: the provider route goes in front of it.
	route = _normalize_model_name("x", provider_name or brand or "", brand=brand).split("/", 1)[0]
	if api_base and route not in KNOWN_ROUTES:
		route = "openai"  # OpenAI-compatible server behind a base URL
	effective = f"{route}/{model}"
	# Embeddings use the plain ollama route; _normalize_model_name returns the chat route.
	if effective.startswith("ollama_chat/"):
		effective = "ollama/" + effective[len("ollama_chat/") :]
	return effective
