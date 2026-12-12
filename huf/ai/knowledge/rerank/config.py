"""Resolve the effective rerank config for one query across sources and agent overrides."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from .base import RerankConfig

_log = logging.getLogger("huf.knowledge.rerank")

DEFAULT_CANDIDATES = 30
DEFAULT_TIMEOUT_MS = 3000
MAX_CANDIDATES = 200


def _truthy(value: Any) -> bool:
	return str(value).lower() in ("1", "true", "yes", "on") if not isinstance(value, bool) else value


def config_from_source(source: Any, name: str | None = None) -> RerankConfig:
	"""Build a RerankConfig from a Knowledge Source doc/dict (missing fields = defaults, off)."""
	get = source.get if hasattr(source, "get") else (lambda k, d=None: getattr(source, k, d))
	candidates = int(get("rerank_candidates") or DEFAULT_CANDIDATES)
	return RerankConfig(
		enabled=_truthy(get("rerank_enabled") or 0),
		provider=get("rerank_provider") or None,
		model=get("rerank_model") or None,
		candidates=max(1, min(candidates, MAX_CANDIDATES)),
		top_k=int(get("rerank_top_k") or 0),
		min_score=float(get("rerank_min_score") or 0),
		timeout_ms=int(get("rerank_timeout_ms") or DEFAULT_TIMEOUT_MS),
		max_cost=float(get("rerank_max_cost_per_query") or 0),
		allow_external=_truthy(get("rerank_allow_external") or 0),
		source=name or get("name"),
	)


def resolve_rerank_config(
	source_configs: Iterable[tuple[str, RerankConfig]],
	agent_overrides: Mapping[str, str | None] | None = None,
) -> RerankConfig:
	"""Pick the config for a (possibly multi-source) query. Ordered ``(source, config)`` pairs.

	Precedence: an Agent Knowledge ``Off`` for a source disables that source's config; ``On``
	enables it (using that source's rerank settings, and requiring a model to be set);
	otherwise the source's own flag. The first enabled source in order wins; conflicting
	provider/model/top-k among enabled sources logs a warning and the winner is recorded
	in ``source``. Returns a disabled config when none apply.
	"""
	overrides = agent_overrides or {}
	enabled: list[RerankConfig] = []
	for name, cfg in source_configs:
		mode = (overrides.get(name) or "").strip().lower()
		if mode == "off":
			continue
		if mode == "on" or cfg.enabled:
			if mode == "on" and not cfg.enabled:
				cfg = RerankConfig(**{**cfg.__dict__, "enabled": True, "overridden_by_agent": True})
			if cfg.model:
				enabled.append(cfg)
	if not enabled:
		return RerankConfig(enabled=False)
	winner = enabled[0]
	for other in enabled[1:]:
		if (other.provider, other.model, other.top_k) != (winner.provider, winner.model, winner.top_k):
			_log.warning(
				"conflicting rerank config across sources; using %s over %s", winner.source, other.source
			)
			break
	return winner
