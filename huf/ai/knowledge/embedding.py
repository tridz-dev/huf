"""
Embedding Infrastructure for Knowledge System.

Provides model-agnostic embedding functions using LiteLLM's unified API.
Supports OpenAI, Gemini, Cohere, HuggingFace, and any LiteLLM-compatible provider.
"""

from typing import Any

import frappe

from .ingestion.embedding_usage import record_response

# Maximum texts per batch request (most APIs cap at 2048, we use conservative default)
DEFAULT_BATCH_SIZE = 100


def get_embedding(
	text: str,
	model: str,
	api_key: str | None = None,
	api_base: str | None = None,
	dimensions: int | None = None,
) -> list[float]:
	"""
	Get embedding vector for a single text string.

	Timeout is configurable via site_config key litellm_embedding_timeout (default: 600s).

	Args:
		text: The text to embed.
		model: LiteLLM model identifier (e.g. 'openai/text-embedding-3-small').
		api_key: Optional API key. If None, resolved from environment or provider config.
		api_base: Optional API base URL for custom endpoints.

	Returns:
		List of floats representing the embedding vector.
	"""
	import litellm

	timeout = frappe.conf.get("litellm_embedding_timeout") or 600

	kwargs = {"model": model, "input": [text]}
	if api_key:
		kwargs["api_key"] = api_key
	if api_base:
		kwargs["api_base"] = api_base

	kwargs["request_timeout"] = timeout
	if dimensions:
		kwargs["dimensions"] = int(dimensions)

	response = litellm.embedding(**kwargs)
	record_response(response, model)
	return response.data[0]["embedding"]


def get_embeddings(
	texts: list[str],
	model: str,
	api_key: str | None = None,
	api_base: str | None = None,
	batch_size: int = DEFAULT_BATCH_SIZE,
	dimensions: int | None = None,
) -> list[list[float]]:
	"""
	Get embedding vectors for multiple texts with batched requests.

	Processes texts in batches to respect API rate limits and payload size constraints.
	Ollama models use batch_size=1 to avoid runner stability issues with batched embed.

	Timeout is configurable via site_config key litellm_embedding_timeout (default: 600s).
	Increase this on slower machines or when using local models like Ollama.

	Args:
		texts: List of texts to embed.
		model: LiteLLM model identifier.
		api_key: Optional API key.
		api_base: Optional API base URL.
		batch_size: Number of texts per API call. Default: 100.
		dimensions: Optional output size (None = model default); passed to LiteLLM as ``dimensions``.

	Returns:
		List of embedding vectors, one per input text (preserves order).
	"""
	import litellm

	if not texts:
		return []

	# Ollama embedding runner can hang on batched requests; force single-item batches
	if model.startswith("ollama/"):
		batch_size = 1

	all_embeddings = []
	timeout = frappe.conf.get("litellm_embedding_timeout") or 600

	for i in range(0, len(texts), batch_size):
		batch = texts[i : i + batch_size]

		kwargs = {"model": model, "input": batch}
		if api_key:
			kwargs["api_key"] = api_key
		if api_base:
			kwargs["api_base"] = api_base

		kwargs["request_timeout"] = timeout
		if dimensions:
			kwargs["dimensions"] = int(dimensions)

		try:
			response = litellm.embedding(**kwargs)
		except Exception as e:
			msg = str(e)
			if "400" in msg and model.startswith("ollama/"):
				frappe.logger("huf").warning(
					"Ollama /api/embed returned 400, retrying with batch_size=1 and /api/embeddings fallback"
				)
				response = litellm.embedding(**kwargs)
			else:
				raise

		record_response(response, model)
		# Sort by index to guarantee order matches input
		sorted_data = sorted(response.data, key=lambda x: x["index"])
		batch_embeddings = [item["embedding"] for item in sorted_data]
		all_embeddings.extend(batch_embeddings)

	return all_embeddings


def resolve_embedding_config(knowledge_source: str) -> dict[str, Any]:
	"""
	Resolve embedding configuration from a Knowledge Source document.

	Reads the embedding_model, vector_dimension, and embedding_provider fields
	from the Knowledge Source DocType and resolves the API key and API base from
	the linked AI Provider.

	Args:
		knowledge_source: Name of the Knowledge Source document.

	Returns:
		Dict with keys: model, dimension, api_key, api_base
	"""
	source = frappe.get_doc("Knowledge Source", knowledge_source)

	model = source.embedding_model
	dimension = source.vector_dimension or 1536
	# Optional chosen output size; the stored vector dimension must follow it.
	dimensions = source.get("embedding_dimensions") or None
	if dimensions:
		dimension = int(dimensions)

	api_key = None
	api_base = None

	if source.embedding_provider:
		provider = frappe.get_doc("AI Provider", source.embedding_provider)
		api_key = provider.get_password("api_key") if provider.api_key else None
		# The AI Provider field is ``api_base_url`` (there is no ``api_base`` field); same precedence as chat:
		# api_base_url first, then url+port for local providers. Without this, embeddings for a provider that
		# only sets api_base_url went to the hosted default endpoint, with the provider's key.
		from huf.ai.providers.litellm import _resolve_api_base

		api_base = _resolve_api_base(provider)

		# Bare names ('gemini-embedding-001') would be routed by LiteLLM to Vertex AI; derive the
		# id from the provider brand like chat does (idempotent for ids that already carry a prefix).
		from huf.ai.knowledge.ingestion.embedding_model_id import effective_embedding_model

		model = effective_embedding_model(
			model,
			provider.get("provider_name") or source.embedding_provider,
			provider.get("provider_brand"),
			api_base,
		)

	# Fallback to site_config for Ollama
	if not api_base:
		api_base = frappe.conf.get("ollama_api_base") or None

	return {
		"model": model,
		"dimension": dimension,
		"dimensions": dimensions,
		"api_key": api_key,
		"api_base": api_base,
	}
