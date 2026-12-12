# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Shared HTTP, retry and pagination plumbing for billing clients.

Rows returned by ``fetch`` are plain dicts::

    {"date": "YYYY-MM-DD" (UTC), "model": str | None, "scope": str, "line_item": str,
     "amount": float (USD dollars), "currency": "USD",
     "input_tokens": int, "output_tokens": int, "cached_tokens": int, "requests": int}

The admin key is only ever placed in a request header. It is never logged, and error
messages are scrubbed of it before they leave this module.
"""

import time
from dataclasses import dataclass, field
from datetime import date

MAX_PAGES = 100
MAX_ATTEMPTS = 3
RETRY_STATUSES = (429, 500, 502, 503, 504)
REQUEST_TIMEOUT = 30
MAX_RETRY_AFTER = 30


class BillingClientError(Exception):
	"""A billing API call failed. The message never contains the API key."""


@dataclass
class FetchResult:
	rows: list[dict] = field(default_factory=list)
	skipped: int = 0  # result entries that could not be parsed or were not USD
	warnings: list[str] = field(default_factory=list)


def _default_http_get(url, headers=None, params=None, timeout=REQUEST_TIMEOUT):
	import requests

	return requests.get(url, headers=headers, params=params, timeout=timeout)


def to_float(value):
	"""Float from a number or numeric string; None when it is neither (or not finite)."""
	if isinstance(value, bool) or value is None:
		return None
	try:
		out = float(value)
	except (TypeError, ValueError):
		return None
	return out if out == out and out not in (float("inf"), float("-inf")) else None


def to_int(value) -> int:
	try:
		return int(value or 0)
	except (TypeError, ValueError):
		return 0


class BaseBillingClient:
	name = "base"
	base_url = ""

	def __init__(self, api_key: str, *, http_get=None, sleep=None, scope: str | None = None):
		if not api_key:
			raise BillingClientError("An admin API key is required.")
		self._api_key = api_key
		self._http_get = http_get or _default_http_get
		self._sleep = sleep or time.sleep
		self.scope = (scope or "").strip() or None

	# -- to be provided by subclasses -------------------------------------------------
	def headers(self) -> dict:
		raise NotImplementedError

	def build_params(self, start: date, end: date, page: str | None) -> dict:
		raise NotImplementedError

	def parse_page(self, payload: dict, result: FetchResult) -> None:
		raise NotImplementedError

	path = ""

	# -- shared -----------------------------------------------------------------------
	def _scrub(self, text) -> str:
		text = str(text)
		if self._api_key:
			text = text.replace(self._api_key, "***")
		return text[:300]

	def _get(self, params: dict) -> dict:
		url = self.base_url + self.path
		last = "unknown error"
		for attempt in range(1, MAX_ATTEMPTS + 1):
			try:
				response = self._http_get(url, headers=self.headers(), params=params, timeout=REQUEST_TIMEOUT)
			except Exception as exc:  # network error: retry
				last = f"request failed ({type(exc).__name__})"
				if attempt < MAX_ATTEMPTS:
					self._sleep(min(2 ** (attempt - 1), MAX_RETRY_AFTER))
					continue
				raise BillingClientError(f"{self.name}: {last}") from None
			status = getattr(response, "status_code", 0)
			if status in RETRY_STATUSES and attempt < MAX_ATTEMPTS:
				try:
					wait = float(response.headers.get("Retry-After") or 0)
				except (TypeError, ValueError, AttributeError):
					wait = 0
				self._sleep(min(wait or 2 ** (attempt - 1), MAX_RETRY_AFTER))
				last = f"HTTP {status}"
				continue
			if status != 200:
				raise BillingClientError(f"{self.name}: HTTP {status}{self._error_detail(response)}")
			try:
				payload = response.json()
			except Exception:
				raise BillingClientError(f"{self.name}: response was not JSON") from None
			if not isinstance(payload, dict):
				raise BillingClientError(f"{self.name}: unexpected response shape")
			return payload
		raise BillingClientError(f"{self.name}: {last}")

	def _error_detail(self, response) -> str:
		try:
			body = response.json()
			err = body.get("error") if isinstance(body, dict) else None
			message = err.get("message") if isinstance(err, dict) else err
			if message:
				return f" - {self._scrub(message)}"
		except Exception:
			pass
		return ""

	def fetch(self, start: date, end: date) -> FetchResult:
		"""All cost rows for UTC days in ``[start, end)``, following pagination.

		Nothing is returned until every page has been read: a mid-way failure raises, so the
		caller never sees a partial window.
		"""
		result = FetchResult()
		page = None
		for _ in range(MAX_PAGES):
			payload = self._get(self.build_params(start, end, page))
			self.parse_page(payload, result)
			if payload.get("has_more") and payload.get("next_page"):
				page = payload["next_page"]
				continue
			return result
		raise BillingClientError(f"{self.name}: more than {MAX_PAGES} pages; narrow the window")
