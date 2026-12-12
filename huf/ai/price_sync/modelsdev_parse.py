"""Pure parsing, compiling and matching of the models.dev catalogue (no I/O, no Frappe state)."""

import re

from huf.ai.price_sync.genai_parse import _name_variants, _provider_ids

# genai-prices provider id -> models.dev provider ids (ids not listed are the same).
_MODELSDEV_ALIASES = {
	"x-ai": ["xai"],
	"aws": ["amazon-bedrock"],
	"together": ["togetherai"],
	"google": ["google", "google-vertex"],
	"anthropic": ["anthropic", "google-vertex-anthropic"],
}
_DATE_SUFFIX = re.compile(r"[-@](\d{8}|\d{4}-\d{2}-\d{2})$")

_LONG_CONTEXT_START = 200000
_RATE_NAMES = ("input", "output", "cache_read", "cache_write")


def _strip_date(name: str) -> str:
	return _DATE_SUFFIX.sub("", name)


def _is_price(value) -> bool:
	return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _modelsdev_tiers(cost: dict) -> dict:
	"""Long-context tiers of a models.dev ``cost`` block: ``{rate: [[start, price], ...]}``.

	Reads the explicit ``tiers`` list (``{"input": .., "tier": {"type": "context",
	"size": N}}``) and, when that is absent, the older ``context_over_200k`` block
	(rates above 200k input tokens). Anything unreadable is ignored (base rate).
	"""
	groups = []  # (start, {rate: price})
	raw_tiers = cost.get("tiers")
	if isinstance(raw_tiers, list):
		for tier in raw_tiers:
			spec = tier.get("tier") if isinstance(tier, dict) else None
			size = spec.get("size") if isinstance(spec, dict) else None
			kind = spec.get("type") if isinstance(spec, dict) else None
			if kind not in (None, "context") or not _is_price(size):
				continue
			groups.append((size, tier))
	if not groups and isinstance(cost.get("context_over_200k"), dict):
		groups.append((_LONG_CONTEXT_START, cost["context_over_200k"]))
	tiers: dict = {}
	for start, block in groups:
		for name in _RATE_NAMES:
			if _is_price(block.get(name)):
				tiers.setdefault(name, []).append([start, float(block[name])])
	return {name: sorted(items) for name, items in tiers.items()}


def parse_modelsdev(raw) -> tuple[dict, int]:
	"""Flatten the models.dev feed to ``({provider: {model_id: rates}}, model_count)``."""
	if not isinstance(raw, dict) or not raw:
		raise ValueError("models.dev feed is empty or not an object")
	providers: dict = {}
	count = 0
	for pid, provider in raw.items():
		models = provider.get("models") if isinstance(provider, dict) else None
		if not isinstance(models, dict):
			continue
		out = {}
		for key, model in models.items():
			cost = model.get("cost") if isinstance(model, dict) else None
			if not isinstance(cost, dict) or not _is_price(cost.get("input")):
				continue
			rates = {name: float(cost[name]) for name in _RATE_NAMES if _is_price(cost.get(name))}
			tiers = _modelsdev_tiers(cost)
			if tiers:
				rates["t"] = tiers
			out[str(model.get("id") or key).lower()] = rates
		if out:
			providers[str(pid).lower()] = out
			count += len(out)
	return providers, count


def compile_modelsdev(feed: dict) -> dict:
	"""Index a parsed models.dev feed: ``{provider: {"exact", "nodate"}}`` (date suffix stripped).

	``nodate`` maps a base name to one entry, deterministically: the undated id
	if the feed has one, else the latest dated snapshot (never an older one when
	a newer exists), whatever the feed order.
	"""
	compiled = {}
	for pid, models in (feed or {}).items():
		nodate: dict = {}
		best: dict = {}
		for model_id, rates in models.items():
			base = _strip_date(model_id)
			stamp = "".join(ch for ch in model_id[len(base) :] if ch.isdigit())
			rank = (not stamp, stamp, model_id)  # undated first, then the newest date
			if base not in best or rank > best[base]:
				best[base] = rank
				nodate[base] = rates
		compiled[pid] = {"exact": models, "nodate": nodate}
	return compiled


def _modelsdev_provider_ids(provider, brand, name: str) -> list[str]:
	ids: list[str] = []
	for pid in _provider_ids(provider, brand, name):
		for alias in _MODELSDEV_ALIASES.get(pid, [pid]):
			if alias not in ids:
				ids.append(alias)
	return ids


def find_modelsdev_rates(feed: dict | None, model_name: str, provider, brand=None):
	"""Raw rates of the model in a compiled models.dev feed, or None.

	Exact id match after stripping a ``provider/`` prefix; then the same ignoring a
	dated suffix (``-20251001``, ``-2025-10-01``) on either side.
	"""
	if not feed or not model_name:
		return None
	for pid in _modelsdev_provider_ids(provider, brand, model_name):
		index = feed.get(pid)
		if not index:
			continue
		variants = _name_variants(model_name, longest_first=(pid == "openrouter"))
		for variant in variants:
			if variant in index["exact"]:
				return index["exact"][variant]
		for variant in variants:
			found = index["nodate"].get(_strip_date(variant))
			if found:
				return found
	return None
