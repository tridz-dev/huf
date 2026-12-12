"""Local cross-encoder reranker (BGE family) via ``sentence_transformers.CrossEncoder``.

Optional: the ``sentence_transformers`` dependency ships in the ``rerank-local`` extra
(``pip install huf[rerank-local]``). Without it the reranker declines with
``skipped_reason="dependency_missing"`` and search falls back to the first-stage order.

Models load lazily, once per worker process and device, and are cached under the site's
private files so a model download never happens during unit tests.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any

import frappe

from .base import RerankBudget, RerankConfig, Reranker, RerankResult, Scored

DEFAULT_DEVICE = "cpu"
_MISSING_DEPENDENCY_MESSAGE = "sentence_transformers is not installed; pip install huf[rerank-local]"
_MODELS: dict[tuple[str, str], Any] = {}
_LOCK = threading.Lock()


class RerankerDependencyMissing(RuntimeError):
	"""Raised when ``sentence_transformers`` is not installed in this environment."""


def model_cache_dir() -> str:
	return frappe.get_site_path("private", "files", "rerank_models")


def resolve_device() -> str:
	"""``device`` from site_config (``huf_rerank_device``); CPU when unset."""
	return str(frappe.conf.get("huf_rerank_device") or DEFAULT_DEVICE)


def load_cross_encoder(model_name: str, device: str) -> Any:
	"""Return the process-wide CrossEncoder for ``(model_name, device)``, loading it on first use."""
	key = (model_name, device)
	with _LOCK:
		model = _MODELS.get(key)
		if model is None:
			try:
				from sentence_transformers import CrossEncoder
			except ImportError as exc:
				raise RerankerDependencyMissing(_MISSING_DEPENDENCY_MESSAGE) from exc
			model = CrossEncoder(model_name, device=device, cache_folder=model_cache_dir())
			_MODELS[key] = model
		return model


def _sigmoid(value: float) -> float:
	return 1.0 / (1.0 + math.exp(-value))


def _order(scores: list[float], top_n: int) -> list[Scored]:
	"""Best first; ties broken by original index so the output is deterministic."""
	ranked = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
	return [Scored(index=i, score=scores[i]) for i in ranked[: max(0, top_n)]]


class BGELocalReranker(Reranker):
	def __init__(self):
		self.model_name: str | None = None
		self.device: str = DEFAULT_DEVICE

	def configure(self, config: RerankConfig) -> None:
		self.model_name = config.model
		self.device = str(config.provider_options.get("device") or resolve_device())

	def rerank(self, query: str, candidates: list[str], top_n: int, budget: RerankBudget) -> RerankResult:
		if not self.model_name:
			return RerankResult(skipped_reason="no_model")
		if not candidates:
			return RerankResult()
		started = time.monotonic()
		try:
			model = load_cross_encoder(self.model_name, self.device)
		except RerankerDependencyMissing:
			return RerankResult(skipped_reason="dependency_missing")
		raw = model.predict([[query, text] for text in candidates])
		scores = [_sigmoid(float(value)) for value in raw]
		latency = (time.monotonic() - started) * 1000.0
		return RerankResult(scored=_order(scores, top_n), latency_ms=latency, cost_estimate=0.0)
