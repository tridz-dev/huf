"""Reranker contract: second-stage scoring of retrieval candidates."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

SCORE_KIND = "rerank"


@dataclass
class Scored:
	"""One reranked candidate: ``index`` points into the candidate list passed in."""

	index: int
	score: float


@dataclass
class RerankBudget:
	"""Limits for one rerank call. ``None``/``0`` means unlimited."""

	timeout_ms: int | None = None
	max_cost: float | None = None


@dataclass
class RerankConfig:
	"""Effective per-query rerank configuration (resolved by ``config.resolve_rerank_config``)."""

	enabled: bool = False
	reranker: str = "litellm"
	provider: str | None = None
	model: str | None = None
	candidates: int = 30
	top_k: int = 0
	min_score: float = 0.0
	timeout_ms: int = 3000
	max_cost: float = 0.0
	allow_external: bool = False
	provider_options: dict[str, Any] = field(default_factory=dict)
	source: str | None = None  # Knowledge Source this config came from
	overridden_by_agent: bool = False

	def budget(self) -> RerankBudget:
		return RerankBudget(timeout_ms=self.timeout_ms or None, max_cost=self.max_cost or None)


@dataclass
class RerankResult:
	scored: list[Scored] = field(default_factory=list)
	latency_ms: float = 0.0
	cost_estimate: float | None = None
	skipped_reason: str | None = None


class Reranker(ABC):
	"""Scores ``candidates`` (texts) against ``query``; scores are 0..1, higher is better."""

	@abstractmethod
	def rerank(
		self, query: str, candidates: list[str], top_n: int, budget: RerankBudget
	) -> RerankResult:
		"""Return up to ``top_n`` scored candidates, best first.

		Implementations may set ``skipped_reason`` (with empty ``scored``) to decline
		(for example a budget cap); raising is also tolerated: the pipeline falls back.
		"""

	def configure(self, config: RerankConfig) -> None:  # noqa: B027
		"""Receive the effective config (provider, model, credentials resolution) before ``rerank``."""
