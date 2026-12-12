"""Pure parsing, compiling and matching of the genai-prices v2 feed (no I/O, no Frappe state)."""

import re

from frappe.utils import nowdate

MAX_REGEX_LENGTH = 200
_STRING_OPS = ("equals", "starts_with", "ends_with", "contains")

# Huf AI Provider name or brand (lowercase) -> genai-prices provider ids, in lookup order.
PROVIDER_MAP = {
	"openai": ["openai"],
	"azure": ["azure", "openai"],
	"azure openai": ["azure", "openai"],
	"anthropic": ["anthropic"],
	"google": ["google"],
	"gemini": ["google"],
	"vertex ai": ["google", "anthropic"],
	"google-vertex": ["google", "anthropic"],
	"vertex_ai": ["google", "anthropic"],
	"mistral": ["mistral"],
	"openrouter": ["openrouter"],
	"xai": ["x-ai"],
	"grok": ["x-ai"],
	"deepseek": ["deepseek"],
	"groq": ["groq"],
	"cohere": ["cohere"],
	"perplexity": ["perplexity"],
	"moonshot": ["moonshotai"],
	"aws bedrock": ["aws"],
	"amazon-bedrock": ["aws"],
	"bedrock": ["aws"],
	"elevenlabs": ["elevenlabs"],
	"meta": ["meta"],
	"togetherai": ["together"],
	"together": ["together"],
}



# ---------------------------------------------------------------- parsing


def _flatten_price(value):
	"""Return ``(number | None, tiers)`` for a plain or tiered price value.

	``tiers`` is a sorted ``[[start, price], ...]`` list, or None for a plain
	price; a tiered value whose tiers cannot be read gives ``[]``.
	"""
	if isinstance(value, bool):
		return None, None
	if isinstance(value, (int, float)):
		return float(value), None
	if isinstance(value, dict) and isinstance(value.get("base"), (int, float)):
		raw_tiers = value.get("tiers")
		if not raw_tiers:
			return float(value["base"]), None
		tiers = []
		for tier in raw_tiers if isinstance(raw_tiers, list) else []:
			start = tier.get("start") if isinstance(tier, dict) else None
			price = tier.get("price") if isinstance(tier, dict) else None
			if (
				isinstance(start, (int, float))
				and isinstance(price, (int, float))
				and not isinstance(start, bool)
				and not isinstance(price, bool)
			):
				tiers.append([start, float(price)])
		return float(value["base"]), sorted(tiers)
	return None, None


def _pick_prices(prices, today: str):
	"""Choose the price block in force today from a plain or conditional ``prices`` value."""
	if isinstance(prices, dict):
		return prices
	if not isinstance(prices, list):
		return None
	dated, plain, anything = [], [], []
	for entry in prices:
		block = entry.get("prices") if isinstance(entry, dict) else None
		if not isinstance(block, dict):
			continue
		anything.append(block)
		constraint = entry.get("constraint") or {}
		if not constraint:
			plain.append(block)
		elif set(constraint) == {"start_date"}:
			start = str(constraint["start_date"])
			if start <= today:
				dated.append((start, block))
		# Time-of-day constraints are not applied.
	if dated:
		return max(dated, key=lambda item: item[0])[1]
	if plain:
		return plain[0]
	return anything[0] if anything else None


def _prepare_rule(rule, stats: dict):
	"""Validate and normalise a match rule for storage.

	String arguments are lowercased (lookups lowercase the model name). A regex
	longer than ``MAX_REGEX_LENGTH`` or that does not compile is dropped and
	counted in ``stats["dropped_patterns"]``: inside ``or`` just that branch goes,
	anywhere else the whole rule is dropped (None) so a match is never widened.
	"""
	if not isinstance(rule, dict) or not rule:
		return None
	out = {}
	for op, arg in rule.items():
		if op in _STRING_OPS:
			if not isinstance(arg, str):
				return None
			out[op] = arg.lower()
		elif op == "regex":
			if not isinstance(arg, str) or len(arg) > MAX_REGEX_LENGTH:
				stats["dropped_patterns"] = stats.get("dropped_patterns", 0) + 1
				return None
			try:
				re.compile(arg, re.IGNORECASE)
			except re.error:
				stats["dropped_patterns"] = stats.get("dropped_patterns", 0) + 1
				return None
			out[op] = arg
		elif op in ("or", "and"):
			subs = arg if isinstance(arg, list) else []
			prepared = [_prepare_rule(sub, stats) for sub in subs]
			if op == "or":
				prepared = [sub for sub in prepared if sub is not None]
				if not prepared:
					return None
			elif not prepared or any(sub is None for sub in prepared):
				return None
			out[op] = prepared
		else:
			return None
	return out


def _compact_model(model: dict, today: str, stats: dict | None = None):
	stats = stats if stats is not None else {}
	block = _pick_prices(model.get("prices"), today)
	rule = _prepare_rule(model.get("match"), stats)
	if not block or rule is None:
		return None
	rates, tiers = {}, {}
	tiered = False
	for out_key, feed_key in (
		("input", "input_mtok"),
		("output", "output_mtok"),
		("cache_read", "cache_read_mtok"),
		("cache_write", "cache_write_mtok"),
	):
		number, price_tiers = _flatten_price(block.get(feed_key))
		if number is not None:
			rates[out_key] = number
			if price_tiers is not None:
				tiered = True
				if price_tiers:
					tiers[out_key] = price_tiers
	if "input" not in rates:
		return None
	entry = {"id": model.get("id"), "m": rule, "r": rates}
	if tiered:
		entry["t"] = tiers
	return entry


def parse_feed(raw, today: str | None = None, stats: dict | None = None) -> tuple[dict, int]:
	"""Flatten the genai-prices v2 list to ``({provider: [model, ...]}, model_count)``.

	``stats`` (optional) receives ``dropped_patterns``: regexes that were rejected.
	"""
	if not isinstance(raw, list) or not raw:
		raise ValueError("price feed is empty or not a list")
	today = today or nowdate()
	stats = stats if stats is not None else {}
	providers: dict = {}
	count = 0
	for provider in raw:
		if not isinstance(provider, dict) or not provider.get("id"):
			continue
		models = []
		for model in provider.get("models") or []:
			if not isinstance(model, dict) or not model.get("match"):
				continue
			entry = _compact_model(model, today, stats)
			if entry:
				models.append(entry)
		if models:
			providers[provider["id"]] = models
			count += len(models)
	return providers, count


# ---------------------------------------------------------------- matching


def _compile_rule(rule):
	"""Turn a match rule into a ``name -> bool`` callable (regexes compiled once)."""
	if not isinstance(rule, dict):
		return lambda name: False
	checks = []
	for op, arg in rule.items():
		if op == "equals":
			checks.append(lambda name, arg=arg: name == arg)
		elif op == "starts_with":
			checks.append(lambda name, arg=arg: name.startswith(arg))
		elif op == "ends_with":
			checks.append(lambda name, arg=arg: name.endswith(arg))
		elif op == "contains":
			checks.append(lambda name, arg=arg: arg in name)
		elif op == "regex":
			try:
				pattern = re.compile(arg, re.IGNORECASE)
			except (re.error, TypeError):
				continue
			checks.append(lambda name, pattern=pattern: pattern.search(name) is not None)
		elif op == "or":
			subs = [_compile_rule(sub) for sub in arg or []]
			checks.append(lambda name, subs=subs: any(sub(name) for sub in subs))
		elif op == "and":
			subs = [_compile_rule(sub) for sub in arg or []]
			if subs:
				checks.append(lambda name, subs=subs: all(sub(name) for sub in subs))
	return lambda name: any(check(name) for check in checks)


def match_rule(rule, name: str) -> bool:
	"""Apply a stored match rule (equals/starts_with/ends_with/contains/regex/or/and).

	Rules are lowercased at sync time, so ``name`` is expected lowercase too.
	"""
	if not name:
		return False
	return _compile_rule(rule)(name)


def _exact_names(rule):
	"""Names of a rule made only of ``equals`` (alone or in ``or``), else None."""
	if not isinstance(rule, dict) or len(rule) != 1:
		return None
	op, arg = next(iter(rule.items()))
	if op == "equals" and isinstance(arg, str):
		return [arg]
	if op == "or":
		names = []
		for sub in arg or []:
			found = _exact_names(sub)
			if found is None:
				return None
			names.extend(found)
		return names or None
	return None


def compile_feed(feed: dict) -> dict:
	"""Index a parsed feed for lookup: ``{provider: {"entries", "exact", "slow"}}``.

	``exact`` maps a name to the first entry position whose rule is only
	equality checks; every other rule is compiled into ``slow`` as
	``(position, matcher)``. Feed order decides which entry wins, so a lookup
	only scans the slow rules that come before the best exact hit.
	"""
	compiled = {}
	for pid, entries in (feed or {}).items():
		exact: dict = {}
		slow = []
		for index, entry in enumerate(entries):
			names = _exact_names(entry.get("m"))
			if names is not None:
				for name in names:
					exact.setdefault(name, index)
			else:
				slow.append((index, _compile_rule(entry.get("m"))))
		compiled[pid] = {"entries": entries, "exact": exact, "slow": slow}
	return compiled


def _name_variants(name: str, longest_first: bool) -> list[str]:
	"""``a/b/c`` -> suffixes ``a/b/c``, ``b/c``, ``c`` (order depends on the provider)."""
	parts = (name or "").strip().lower().split("/")
	variants = ["/".join(parts[i:]) for i in range(len(parts)) if "/".join(parts[i:])]
	return variants if longest_first else list(reversed(variants))


def _provider_ids(provider: str | None, brand: str | None, name: str) -> list[str]:
	ids: list[str] = []
	keys = [(brand or "").strip().lower(), (provider or "").strip().lower()]
	if "/" in name:
		keys.append(name.split("/", 1)[0].lower())
	for key in keys:
		for pid in PROVIDER_MAP.get(key, []):
			if pid not in ids:
				ids.append(pid)
		if ids:
			break
	return ids


def find_genai_entry(feed: dict | None, model_name: str, provider: str | None, brand: str | None = None):
	"""First feed model matching ``model_name`` for the provider, or None.

	``feed`` is a compiled feed (see ``compile_feed``).
	"""
	if not feed or not model_name:
		return None
	for pid in _provider_ids(provider, brand, model_name):
		index = feed.get(pid)
		if not index:
			continue
		variants = _name_variants(model_name, longest_first=(pid == "openrouter"))
		if pid == "openrouter":
			# "openrouter/vendor/model": the vendor prefix is part of OpenRouter's ids.
			variants = [v for v in variants if not v.startswith("openrouter/")]
		best = min((index["exact"][v] for v in variants if v in index["exact"]), default=None)
		for position, matcher in index["slow"]:
			if best is not None and position > best:
				break
			if any(matcher(variant) for variant in variants):
				return index["entries"][position]
		if best is not None:
			return index["entries"][best]
	return None


def _tier_threshold(tiers) -> float | None:
	"""Input-token count above which the first tier starts, or None when unknown."""
	starts = [tier[0] for tier_list in (tiers or {}).values() for tier in tier_list]
	return min(starts) if starts else None


def _rates_from_entry(entry: dict, input_tokens: int | None = None) -> tuple[dict, bool]:
	"""``(rates, tier_applied)``; tier rates apply only when ``input_tokens`` is given and above a tier start."""
	raw = dict(entry["r"])
	tiers = entry.get("t")
	tier_applied = False
	if input_tokens is not None and isinstance(tiers, dict):
		for key, tier_list in tiers.items():
			matching = [price for start, price in tier_list if input_tokens > start]
			if matching and key in raw:
				raw[key] = matching[-1]
				tier_applied = True
	input_rate = raw["input"]
	cache_read = raw.get("cache_read")
	cache_write = raw.get("cache_write")
	output = raw.get("output")
	return {
		"input": input_rate,
		"output": output if output is not None else 0.0,
		# Same defaults as the LiteLLM rates: no dedicated cache price bills at the input rate.
		"cache_read": cache_read if cache_read is not None else input_rate,
		"cache_write": cache_write if cache_write is not None else input_rate,
	}, tier_applied
