# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Retry jitter and an opt-in circuit breaker for LLM provider calls.

Only the model request is ever retried or short-circuited here; tool executions run after a
response arrives and are never repeated. No litellm import: the clock, RNG and cache are
injectable so every rule is unit-testable without network or a bench.

Site config (all optional):
  huf_llm_retry_jitter            1 (default) | 0  - jitter on 429/5xx backoff sleeps
  huf_llm_retry_max_attempts      5 (default), clamped 1..8
  huf_llm_breaker_enabled         0 (default) | 1  - per provider+model circuit breaker
  huf_llm_breaker_threshold       5 (default), clamped 1..100 consecutive failures
  huf_llm_breaker_cooldown_seconds 60 (default), clamped 5..3600
"""

from __future__ import annotations

import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

MAX_DELAY_SECONDS = 60
_RETRY_AFTER_JITTER_CAP = 1.0
# Final failures of these kinds (after retries are exhausted) count towards opening the breaker.
# Auth, bad request, model-not-found, quota and context errors are not outages and never count.
BREAKER_KINDS = frozenset({"rate_limited", "server_error", "timeout"})
CIRCUIT_OPEN_KIND = "circuit_open"

_clock = time.time


def _conf(name: str, default):
	try:
		import frappe

		value = frappe.conf.get(name)
	except Exception:  # no site bound (unit tests, early boot)
		return default
	return value if isinstance(value, (bool, int, float, str)) else default


def _int_conf(name: str, default: int, lo: int, hi: int) -> int:
	try:
		value = int(_conf(name, default))
	except (TypeError, ValueError):
		value = default
	return max(lo, min(hi, value))


def max_attempts() -> int:
	return _int_conf("huf_llm_retry_max_attempts", 5, 1, 8)


def jitter_enabled() -> bool:
	try:
		return bool(int(_conf("huf_llm_retry_jitter", 1)))
	except (TypeError, ValueError):
		return True


def breaker_enabled() -> bool:
	try:
		return bool(int(_conf("huf_llm_breaker_enabled", 0)))
	except (TypeError, ValueError):
		return False


def parse_retry_after(value, now: float | None = None) -> float | None:
	"""Seconds from a Retry-After value: delta-seconds or an HTTP date. None when unusable."""
	if value is None:
		return None
	try:
		seconds = float(value)
		return seconds if seconds >= 0 else None
	except (TypeError, ValueError):
		pass
	try:
		when = parsedate_to_datetime(str(value))
	except (TypeError, ValueError, IndexError):
		return None
	if when is None:
		return None
	if when.tzinfo is None:
		when = when.replace(tzinfo=timezone.utc)
	current = _clock() if now is None else now
	return max(0.0, when.timestamp() - current)


def backoff_delay(attempt: int, retry_after: float | None = None, rng=random.random, jitter: bool | None = None) -> float:
	"""Seconds to sleep before retry ``attempt`` (0-indexed). Capped; never below an explicit Retry-After."""
	jitter = jitter_enabled() if jitter is None else jitter
	if retry_after is not None and retry_after >= 0:
		base = min(float(retry_after), MAX_DELAY_SECONDS)
		if not jitter:
			return base
		extra = rng() * min(_RETRY_AFTER_JITTER_CAP, 0.1 * base)
		return min(base + extra, MAX_DELAY_SECONDS)
	base = min(2 ** max(0, attempt), MAX_DELAY_SECONDS)
	if not jitter:
		return base
	return base / 2 + rng() * base / 2


# --- circuit breaker -----------------------------------------------------------------------------


def _key(provider, model) -> str:
	return f"huf_llm_breaker:{provider or ''}:{model or ''}"


def _cache(cache=None):
	if cache is not None:
		return cache
	import frappe

	return frappe.cache()


def _cooldown() -> int:
	return _int_conf("huf_llm_breaker_cooldown_seconds", 60, 5, 3600)


def _threshold() -> int:
	return _int_conf("huf_llm_breaker_threshold", 5, 1, 100)


def _state(cache, key) -> dict:
	try:
		# Bypass frappe's per-request local cache so a long run sees other workers' changes.
		raw = cache.get_value(key, use_local_cache=False)
	except TypeError:  # older frappe without the kwarg
		raw = cache.get_value(key, expires=True)
	return raw if isinstance(raw, dict) else {}


def remaining_open_seconds(provider, model, cache=None) -> int:
	"""Seconds the breaker stays open for this provider+model; 0 when closed or half-open.

	Half-open (cooldown elapsed): one caller wins an atomic probe token and proceeds; others see
	the circuit as still open. Failures to reach the cache fail open (0)."""
	if not breaker_enabled():
		return 0
	try:
		cache = _cache(cache)
		key = _key(provider, model)
		opened_until = float(_state(cache, key).get("opened_until") or 0)
		if not opened_until:
			return 0
		now = _clock()
		if now < opened_until:
			return max(1, int(opened_until - now + 0.999))
		return 0 if _claim_probe(cache, key) else 1
	except Exception:
		return 0


def _claim_probe(cache, key) -> bool:
	"""Atomic one-shot probe slot after the cooldown; fails open if the cache cannot do SET NX."""
	try:
		return bool(cache.set(cache.make_key(key + ":probe"), "1", ex=min(_cooldown(), 30), nx=True))
	except Exception:
		return True


def _release_probe(cache, key) -> None:
	try:
		cache.delete(cache.make_key(key + ":probe"))
	except Exception:
		pass


def record_success(provider, model, cache=None) -> bool:
	"""Close the breaker after a successful request. Always returns True (the call was served)."""
	if not breaker_enabled():
		return True
	try:
		cache = _cache(cache)
		key = _key(provider, model)
		if _state(cache, key):
			cache.delete_value(key)
			_release_probe(cache, key)
	except Exception:
		pass
	return True


def record_failure(provider, model, kind, cache=None) -> bool:
	"""Count a final failure; returns True when it opened the breaker. Racy increments are tolerated."""
	if not breaker_enabled():
		return False
	if kind not in BREAKER_KINDS:
		# A half-open probe that failed for another reason must not strand the probe slot.
		try:
			_release_probe(_cache(cache), _key(provider, model))
		except Exception:
			pass
		return False
	try:
		cache = _cache(cache)
		key = _key(provider, model)
		state = _state(cache, key)
		half_open = bool(state.get("opened_until")) and _clock() >= float(state["opened_until"])
		# A failed half-open probe re-opens immediately.
		fails = _threshold() if half_open else int(state.get("fails") or 0) + 1
		cooldown = _cooldown()
		if fails >= _threshold():
			cache.set_value(key, {"fails": fails, "opened_until": _clock() + cooldown}, expires_in_sec=cooldown * 20)
			_release_probe(cache, key)
			return True
		cache.set_value(key, {"fails": fails, "opened_until": 0}, expires_in_sec=max(cooldown * 20, 600))
	except Exception:
		pass
	return False


def circuit_open_message(provider, remaining: int) -> str:
	who = f'"{provider}"' if provider else "This provider"
	return (
		f"The AI provider {who} has been failing repeatedly, so new requests are paused. "
		f"Please try again in about {max(1, int(remaining))} seconds."
	)


def circuit_open_error(provider, model):
	"""A ``ProviderUnavailableError`` to raise when the breaker is open for provider+model, else None."""
	remaining = remaining_open_seconds(provider, model)
	if not remaining:
		return None
	from huf.ai.providers.unavailable import ProviderUnavailableError

	return ProviderUnavailableError(
		circuit_open_message(provider, remaining),
		log_message=f"Circuit open for {provider}/{model}; {remaining}s remaining",
		kind=CIRCUIT_OPEN_KIND,
	)


def record_error(provider, model, exc):
	"""Count a ``ProviderUnavailableError`` (never the breaker's own) and return it for re-raising."""
	kind = getattr(exc, "kind", None)
	if kind != CIRCUIT_OPEN_KIND:
		record_failure(provider, model, kind)
	return exc


def record_stream_failure(opened: bool, provider, model, exc) -> None:
	"""Count a litellm exception raised before the stream opened; mid-stream failures never count."""
	if opened:
		return
	import litellm

	status = getattr(exc, "status_code", None)
	if isinstance(exc, litellm.Timeout):
		kind = "timeout"
	elif status is None:
		kind = "unknown"  # local/unclassified errors never count as an outage
	else:
		from huf.ai.providers.errors import classify_status

		kind = classify_status(status, "")
	record_failure(provider, model, kind)
