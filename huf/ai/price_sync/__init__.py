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
MIN_MODEL_COUNT = 50
STALE_AFTER_DAYS = 14
_CACHE_KEY = "huf_genai_prices_meta"
_MODELSDEV_CACHE_KEY = "huf_modelsdev_prices_meta"

from huf.ai.price_sync.genai_parse import (  # noqa: F401
	PROVIDER_MAP,
	MAX_REGEX_LENGTH,
	_STRING_OPS,
	_compact_model,
	_compile_rule,
	_exact_names,
	_flatten_price,
	_name_variants,
	_pick_prices,
	_prepare_rule,
	_provider_ids,
	_rates_from_entry,
	_tier_threshold,
	compile_feed,
	find_genai_entry,
	match_rule,
	parse_feed,
)
from huf.ai.price_sync.modelsdev_parse import (  # noqa: F401
	_DATE_SUFFIX,
	_LONG_CONTEXT_START,
	_MODELSDEV_ALIASES,
	_RATE_NAMES,
	_modelsdev_provider_ids,
	_modelsdev_tiers,
	_strip_date,
	_is_price,
	compile_modelsdev,
	find_modelsdev_rates,
	parse_modelsdev,
)

_memo: dict = {"key": None, "feed": None, "failed": None}
_modelsdev_memo: dict = {"key": None, "feed": None, "failed": None}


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
		providers, count = parse_feed(json.loads(content), today=nowdate(), stats=stats)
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
	try:
		from huf.ai.price_sync import price_check

		price_check.run_price_check()
	except Exception:
		frappe.log_error(title="Price check", message=frappe.get_traceback())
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
