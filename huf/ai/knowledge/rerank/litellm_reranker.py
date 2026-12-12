"""Hosted rerank through ``litellm.rerank`` (Cohere, Jina, Voyage, Azure, Bedrock...)."""

from __future__ import annotations

import math
import time
from typing import Any

import frappe

from .base import RerankBudget, RerankConfig, Reranker, RerankResult, Scored

# Hosted rerank APIs bill per "search" of up to this many documents.
DOCS_PER_SEARCH = 100


def resolve_provider_credentials(provider: str | None) -> dict[str, Any]:
	"""API key / base URL from the linked AI Provider (mirrors ``embedding.resolve_embedding_config``)."""
	if not provider:
		return {"api_key": None, "api_base": None}
	doc = frappe.get_doc("AI Provider", provider)
	api_key = doc.get_password("api_key") if doc.api_key else None
	api_base = getattr(doc, "api_base_url", None) or None
	if not api_base and getattr(doc, "is_local_llm", False):
		url, port = getattr(doc, "url", None), getattr(doc, "port", None)
		if url:
			api_base = f"{url}:{port}" if port else url
	return {"api_key": api_key, "api_base": api_base}


def estimate_cost(model: str | None, n_docs: int) -> float | None:
	"""Estimated USD for one rerank call, or ``None`` when the price is unknown."""
	try:
		import litellm

		info = (litellm.model_cost or {}).get(model or "") or {}
		per_query = info.get("input_cost_per_query")
	except Exception:  # noqa: BLE001
		return None
	if not per_query:
		return None
	return float(per_query) * max(1, math.ceil(n_docs / DOCS_PER_SEARCH))


def _field(obj: Any, name: str):
	return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


class LiteLLMReranker(Reranker):
	def __init__(self):
		self.model: str | None = None
		self.credentials: dict[str, Any] = {}

	def configure(self, config: RerankConfig) -> None:
		self.model = config.model
		self.credentials = resolve_provider_credentials(config.provider)

	def rerank(self, query: str, candidates: list[str], top_n: int, budget: RerankBudget) -> RerankResult:
		if not self.model:
			return RerankResult(skipped_reason="no_model")
		if not candidates:
			return RerankResult()
		cost = estimate_cost(self.model, len(candidates))
		if budget.max_cost and cost is not None and cost > budget.max_cost:
			return RerankResult(cost_estimate=cost, skipped_reason="budget_exceeded")

		import litellm

		kwargs: dict[str, Any] = {
			"model": self.model,
			"query": query,
			"documents": list(candidates),
			"top_n": max(1, min(top_n, len(candidates))),
		}
		if self.credentials.get("api_key"):
			kwargs["api_key"] = self.credentials["api_key"]
		if self.credentials.get("api_base"):
			kwargs["api_base"] = self.credentials["api_base"]
		if budget.timeout_ms:
			kwargs["timeout"] = budget.timeout_ms / 1000.0

		started = time.monotonic()
		response = litellm.rerank(**kwargs)
		latency = (time.monotonic() - started) * 1000.0

		scored = []
		for row in _field(response, "results") or []:
			index, score = _field(row, "index"), _field(row, "relevance_score")
			if isinstance(index, int) and 0 <= index < len(candidates) and score is not None:
				scored.append(Scored(index=index, score=float(score)))
		scored.sort(key=lambda s: s.score, reverse=True)
		return RerankResult(scored=scored, latency_ms=latency, cost_estimate=cost)
