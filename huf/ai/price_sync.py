"""Sync and lookup of the genai-prices and models.dev model price lists.

pydantic/genai-prices is a curated, community-maintained price list that is
updated daily. A scheduled job downloads its v2 data file, flattens it to the
few numbers Huf needs (USD per 1M tokens) and stores the result on the
``AI Price Sync`` single DocType. Prices are never fetched while serving a
request: lookups read the stored copy, which is kept as-is when a sync fails.

Stored shape (``prices_json``)::

	{"<provider id>": [{"id": "gpt-4o-mini", "m": <match rule>,
	                     "r": {"input": .., "output": .., "cache_read": .., "cache_write": ..},
	                     "t": {"input": [[200000, 6.0]], ...}}]}

``r`` holds the base rates. ``t`` is present only when the feed prices the model
in tiers (for example a higher rate above 200k input tokens); it maps a rate
name to ``[[start, price], ...]`` (input tokens above ``start`` bill at
``price``). Match rules are validated at sync time (regexes that are too long or
do not compile are dropped) and string arguments are lowercased; lookups use a
per-process compiled copy keyed by the sync timestamp.
"""

import hashlib
import json
import re
from contextlib import closing

import frappe
from frappe import _
from frappe.utils import get_datetime, getdate, now_datetime, nowdate

DOCTYPE = "AI Price Sync"
FEED_URL = "https://raw.githubusercontent.com/pydantic/genai-prices/main/prices/new_data/v2/data.json"
FETCH_TIMEOUT = 10  # seconds
MAX_FEED_BYTES = 5 * 1024 * 1024
MODELSDEV_URL = "https://models.dev/api.json"
MODELSDEV_MAX_BYTES = 15 * 1024 * 1024
MAX_REGEX_LENGTH = 200
MIN_MODEL_COUNT = 50
STALE_AFTER_DAYS = 14
_CACHE_KEY = "huf_genai_prices_meta"
_MODELSDEV_CACHE_KEY = "huf_modelsdev_prices_meta"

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

_memo: dict = {"key": None, "feed": None, "failed": None}
_STRING_OPS = ("equals", "starts_with", "ends_with", "contains")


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


def get_genai_entry(
	model_name: str,
	provider: str | None,
	brand: str | None = None,
	extra_names=(),
	input_tokens: int | None = None,
):
	"""Look the model up in the stored feed.

	Returns None, or ``{"rates", "tiered", "threshold", "tier_applied"}``:
	``rates`` are the base rates unless ``input_tokens`` is above a stored tier
	start; ``threshold`` is the first tier's start (None when the feed is tiered
	but no tier data is stored, e.g. a copy synced by an older version).
	"""
	feed = load_feed()
	if not feed:
		return None
	for name in (model_name, *extra_names):
		entry = find_genai_entry(feed, name, provider, brand)
		if entry:
			rates, tier_applied = _rates_from_entry(entry, input_tokens)
			tiered = "t" in entry
			return {
				"rates": rates,
				"tiered": tiered,
				"threshold": _tier_threshold(entry.get("t")) if tiered and isinstance(entry.get("t"), dict) else None,
				"tier_applied": tier_applied,
			}
	return None


def get_genai_rates(model_name: str, provider: str | None, brand: str | None = None, extra_names=()):
	"""USD-per-1M base rates for the model from the synced genai-prices list, or None."""
	found = get_genai_entry(model_name, provider, brand, extra_names)
	return found["rates"] if found else None


# ---------------------------------------------------------------- stored copy


def get_sync_meta() -> dict:
	"""Small summary of the stored copy (cached in Redis; cleared on sync)."""
	try:
		cached = frappe.cache().get_value(_CACHE_KEY)
		if cached is not None:
			return _with_freshness(cached)
	except Exception:
		pass
	meta = {"last_synced_at": None, "feed_version": None, "last_status": None, "model_count": 0}
	try:
		for key in meta:
			meta[key] = frappe.db.get_single_value(DOCTYPE, key) or meta[key]
		meta["last_synced_at"] = str(meta["last_synced_at"]) if meta["last_synced_at"] else None
		frappe.cache().set_value(_CACHE_KEY, meta, expires_in_sec=3600)
	except Exception:
		pass
	return _with_freshness(meta)


def _with_freshness(meta: dict) -> dict:
	meta = dict(meta)
	synced = meta.get("last_synced_at")
	age_days = None
	if synced:
		try:
			age_days = (now_datetime() - get_datetime(synced)).total_seconds() / 86400
		except Exception:
			age_days = None
	meta["age_days"] = age_days
	meta["fresh"] = age_days is not None and age_days <= STALE_AFTER_DAYS
	return meta


def is_fresh() -> bool:
	return get_sync_meta()["fresh"]


def pricing_version(meta: dict | None = None) -> str:
	meta = meta or get_sync_meta()
	label = meta.get("feed_version") or (str(meta.get("last_synced_at") or "")[:10]) or "unknown"
	return f"genai-prices@{label}"


def load_feed() -> dict | None:
	"""The stored feed, compiled for lookup (memoised per process by sync timestamp)."""
	meta_key = get_sync_meta().get("last_synced_at")
	if not meta_key:
		return None
	if _memo["key"] == meta_key and _memo["feed"] is not None:
		return _memo["feed"]
	if _memo["failed"] == meta_key:
		return None
	try:
		raw = frappe.db.get_single_value(DOCTYPE, "prices_json")
		feed = compile_feed(json.loads(raw)) if raw else None
	except Exception:
		feed = None
		# Corrupt data stays corrupt until the next sync: do not re-parse it on every call.
		_memo["failed"] = meta_key
	if feed is None:
		return None
	_memo.update(key=meta_key, feed=feed)
	return feed


def _clear_cache():
	_memo.update(key=None, feed=None, failed=None)
	try:
		frappe.cache().delete_key(_CACHE_KEY)
	except Exception:
		pass


# ---------------------------------------------------------------- sync


def _record_status(status: str):
	frappe.db.set_single_value(DOCTYPE, {"last_status": status[:140], "source_url": FEED_URL})
	frappe.db.commit()
	_clear_cache()


def _download(requests, url: str | None = None, max_bytes: int | None = None) -> bytes:
	"""Fetch a feed (genai-prices by default), aborting once it exceeds ``max_bytes``."""
	url = url or FEED_URL
	max_bytes = max_bytes or MAX_FEED_BYTES
	response = requests.get(url, timeout=FETCH_TIMEOUT, stream=True)
	with closing(response):
		response.raise_for_status()
		try:
			declared = int(response.headers.get("Content-Length") or 0)
		except (TypeError, ValueError):
			declared = 0
		if declared > max_bytes:
			raise ValueError(f"price feed is larger than {max_bytes // (1024 * 1024)} MB")
		chunks, size = [], 0
		for chunk in response.iter_content(chunk_size=65536):
			size += len(chunk)
			if size > max_bytes:
				raise ValueError(f"price feed is larger than {max_bytes // (1024 * 1024)} MB")
			chunks.append(chunk)
	return b"".join(chunks)


def sync_genai_prices() -> dict:
	"""Download, validate and store the genai-prices list. Keeps the last good copy on failure."""
	import requests

	try:
		content = _download(requests)
		stats: dict = {}
		providers, count = parse_feed(json.loads(content), stats=stats)
		if count < MIN_MODEL_COUNT:
			raise ValueError(f"price feed has only {count} priced models (minimum {MIN_MODEL_COUNT})")
	except Exception as exc:
		status = f"Failed: {exc!s}"
		try:
			_record_status(status)
		except Exception:
			frappe.log_error(title="genai-prices sync", message=status)
		return {"ok": False, "status": status, **_public_meta()}

	now = now_datetime()
	version = f"{getdate(now).isoformat()}.{hashlib.sha256(content).hexdigest()[:7]}"
	status = f"OK: {count} models"
	if stats.get("dropped_patterns"):
		status += f", {stats['dropped_patterns']} patterns dropped"
	frappe.db.set_single_value(
		DOCTYPE,
		{
			"source_url": FEED_URL,
			"last_synced_at": now,
			"last_status": status,
			"model_count": count,
			"feed_version": version,
			"prices_json": json.dumps(providers, separators=(",", ":")),
		},
	)
	frappe.db.commit()
	_clear_cache()
	return {"ok": True, "status": status, **_public_meta()}


def _public_meta() -> dict:
	meta = get_sync_meta()
	return {
		"last_synced_at": meta.get("last_synced_at"),
		"model_count": meta.get("model_count"),
		"feed_version": meta.get("feed_version"),
		"stale": not meta.get("fresh"),
	}


# ---------------------------------------------------------------- models.dev
#
# models.dev (https://models.dev, MIT, used by opencode) is a community model
# catalogue: ``{provider_id: {"models": {model_id: {"cost": {"input", "output",
# "cache_read", "cache_write"}}}}}`` with USD per 1M tokens. It is stored on the
# same single DocType in separate fields, as ``{provider: {model_id: rates}}``.

# genai-prices provider id -> models.dev provider ids (ids not listed are the same).
_MODELSDEV_ALIASES = {
	"x-ai": ["xai"],
	"aws": ["amazon-bedrock"],
	"together": ["togetherai"],
	"google": ["google", "google-vertex"],
	"anthropic": ["anthropic", "google-vertex-anthropic"],
}
_DATE_SUFFIX = re.compile(r"[-@](\d{8}|\d{4}-\d{2}-\d{2})$")
_modelsdev_memo: dict = {"key": None, "feed": None, "failed": None}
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


def get_modelsdev_meta() -> dict:
	"""Summary of the stored models.dev copy (cached in Redis; cleared on sync)."""
	try:
		cached = frappe.cache().get_value(_MODELSDEV_CACHE_KEY)
		if cached is not None:
			return _with_freshness(cached)
	except Exception:
		pass
	meta = {"last_synced_at": None, "feed_version": None, "last_status": None, "model_count": 0}
	fields = {
		"last_synced_at": "modelsdev_last_synced_at",
		"feed_version": "modelsdev_feed_version",
		"last_status": "modelsdev_last_status",
		"model_count": "modelsdev_model_count",
	}
	try:
		for key, fieldname in fields.items():
			meta[key] = frappe.db.get_single_value(DOCTYPE, fieldname) or meta[key]
		meta["last_synced_at"] = str(meta["last_synced_at"]) if meta["last_synced_at"] else None
		frappe.cache().set_value(_MODELSDEV_CACHE_KEY, meta, expires_in_sec=3600)
	except Exception:
		pass
	return _with_freshness(meta)


def modelsdev_pricing_version(meta: dict | None = None) -> str:
	meta = meta or get_modelsdev_meta()
	label = meta.get("feed_version") or (str(meta.get("last_synced_at") or "")[:10]) or "unknown"
	return f"models.dev@{label}"


def load_modelsdev() -> dict | None:
	meta_key = get_modelsdev_meta().get("last_synced_at")
	if not meta_key:
		return None
	if _modelsdev_memo["key"] == meta_key and _modelsdev_memo["feed"] is not None:
		return _modelsdev_memo["feed"]
	if _modelsdev_memo["failed"] == meta_key:
		return None
	try:
		raw = frappe.db.get_single_value(DOCTYPE, "modelsdev_prices_json")
		feed = compile_modelsdev(json.loads(raw)) if raw else None
	except Exception:
		feed = None
		_modelsdev_memo["failed"] = meta_key
	if feed is None:
		return None
	_modelsdev_memo.update(key=meta_key, feed=feed)
	return feed


def get_modelsdev_rates(model_name: str, provider, brand=None, extra_names=(), input_tokens: int | None = None):
	"""USD-per-1M rates for the model from the synced models.dev copy, or None.

	Base rates, unless ``input_tokens`` is above a stored long-context tier start.
	"""
	feed = load_modelsdev()
	if not feed:
		return None
	for name in (model_name, *extra_names):
		raw = find_modelsdev_rates(feed, name, provider, brand)
		if raw:
			base = {key: value for key, value in raw.items() if key != "t"}
			return _rates_from_entry({"r": base, "t": raw.get("t")}, input_tokens)[0]
	return None


def _clear_modelsdev_cache():
	_modelsdev_memo.update(key=None, feed=None, failed=None)
	try:
		frappe.cache().delete_key(_MODELSDEV_CACHE_KEY)
	except Exception:
		pass


def sync_modelsdev_prices() -> dict:
	"""Download, validate and store the models.dev catalogue. Keeps the last good copy on failure."""
	import requests

	try:
		content = _download(requests, MODELSDEV_URL, MODELSDEV_MAX_BYTES)
		providers, count = parse_modelsdev(json.loads(content))
		if count < MIN_MODEL_COUNT:
			raise ValueError(f"models.dev feed has only {count} priced models (minimum {MIN_MODEL_COUNT})")
	except Exception as exc:
		status = f"Failed: {exc!s}"
		try:
			frappe.db.set_single_value(DOCTYPE, "modelsdev_last_status", status[:140])
			frappe.db.commit()
			_clear_modelsdev_cache()
		except Exception:
			frappe.log_error(title="models.dev sync", message=status)
		return {"ok": False, "status": status, **_modelsdev_public_meta()}

	now = now_datetime()
	status = f"OK: {count} models"
	frappe.db.set_single_value(
		DOCTYPE,
		{
			"modelsdev_last_synced_at": now,
			"modelsdev_last_status": status,
			"modelsdev_model_count": count,
			"modelsdev_feed_version": f"{getdate(now).isoformat()}.{hashlib.sha256(content).hexdigest()[:7]}",
			"modelsdev_prices_json": json.dumps(providers, separators=(",", ":")),
		},
	)
	frappe.db.commit()
	_clear_modelsdev_cache()
	return {"ok": True, "status": status, **_modelsdev_public_meta()}


def _modelsdev_public_meta() -> dict:
	meta = get_modelsdev_meta()
	return {
		"last_synced_at": meta.get("last_synced_at"),
		"model_count": meta.get("model_count"),
		"feed_version": meta.get("feed_version"),
		"stale": not meta.get("fresh"),
	}


def sync_all_prices() -> dict:
	"""Sync both feeds (scheduled daily job). One failing feed does not stop the other."""
	results = {}
	for key, label, sync in (
		("genai", "genai-prices", sync_genai_prices),
		("modelsdev", "models.dev", sync_modelsdev_prices),
	):
		try:
			results[key] = sync()
		except Exception as exc:
			frappe.log_error(title=f"{label} sync", message=frappe.get_traceback())
			results[key] = {"ok": False, "status": f"Failed: {exc!s}"[:140]}
	genai, modelsdev = results["genai"], results["modelsdev"]
	return {"ok": genai["ok"] and modelsdev["ok"], "genai": genai, "modelsdev": modelsdev}


@frappe.whitelist(methods=["POST"])
def sync_prices_now() -> dict:
	"""Refresh both price lists immediately (System Manager only).

	The top level keeps the genai-prices fields (``ok`` is the genai-prices result);
	``combined_ok`` is true only when both feeds synced, and ``genai`` and
	``modelsdev`` hold each feed's result.
	"""
	frappe.only_for("System Manager")
	result = sync_all_prices()
	for label, key in (("genai-prices", "genai"), ("models.dev", "modelsdev")):
		if not result[key]["ok"]:
			frappe.msgprint(
				_("{0} sync failed: {1}").format(label, result[key]["status"]), indicator="red"
			)
	return {**result["genai"], "combined_ok": result["ok"], "genai": result["genai"], "modelsdev": result["modelsdev"]}
