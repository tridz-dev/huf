"""HTTP client for the Huf v1 API."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

from huf_cli.terminal import clean_line

API_PREFIX = "/huf/api/v1"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_ERROR_BYTES = 64 * 1024
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


class ApiError(Exception):
	def __init__(self, status: int, code: str, message: str, details: dict | None = None, retry_after: float = 0):
		super().__init__(clean_line(message))
		self.status = status
		self.code = code
		self.details = details or {}
		self.retry_after = retry_after


class NetworkError(Exception):
	"""The site could not be reached, or did not answer like a Huf site."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
	"""A redirect would carry the API key to another address."""

	def redirect_request(self, *args, **kwargs):
		return None


def _read(response, limit: int) -> bytes:
	data = response.read(limit + 1)
	if len(data) > limit:
		raise ValueError("the answer is too large")
	return data


def is_loopback(host: str) -> bool:
	return host in LOOPBACK_HOSTS or host.endswith(".localhost")


def normalize_site(value: str) -> str:
	"""Return ``scheme://host[:port]``. Plain HTTP is accepted for this computer only."""
	parts = urllib.parse.urlsplit(value if "://" in value else f"https://{value}")
	host = (parts.hostname or "").lower()
	if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
		raise ValueError(f"'{value}' is not a valid site address.")
	if parts.scheme == "http" and not is_loopback(host):
		raise ValueError(f"'{value}' must use https. Plain http is only allowed for a site on this computer.")
	shown = f"[{host}]" if ":" in host else host
	return f"{parts.scheme}://{shown}" + (f":{parts.port}" if parts.port else "")


class Client:
	def __init__(self, site: str, api_key: str | None = None):
		self.site = normalize_site(site)
		self.api_key = api_key
		parts = urllib.parse.urlsplit(self.site)
		self._host = parts.netloc
		self._base = self.site
		handlers: list = [_NoRedirect()]
		if is_loopback(parts.hostname or ""):
			handlers.append(urllib.request.ProxyHandler({}))
			if (parts.hostname or "").endswith(".localhost"):
				# Bench site names do not resolve everywhere; the Host header picks the site.
				self._base = f"{parts.scheme}://127.0.0.1" + (f":{parts.port}" if parts.port else "")
		self._opener = urllib.request.build_opener(*handlers)

	def get(self, path: str, timeout: float = 30) -> dict:
		return self.request("GET", path, timeout=timeout)

	def post(self, path: str, body: dict | None = None, timeout: float = 30) -> dict:
		return self.request("POST", path, body or {}, timeout=timeout)

	def request(self, method: str, path: str, body: dict | None = None, timeout: float = 30) -> dict:
		headers = {"Accept": "application/json", "Host": self._host, "User-Agent": "huf-cli"}
		data = None
		if body is not None:
			data = json.dumps(body).encode()
			headers["Content-Type"] = "application/json"
		if self.api_key:
			headers["X-Huf-Api-Key"] = self.api_key
		request = urllib.request.Request(self._base + API_PREFIX + path, data=data, headers=headers, method=method)
		try:
			with self._opener.open(request, timeout=timeout) as response:
				payload = json.loads(_read(response, MAX_RESPONSE_BYTES))
		except urllib.error.HTTPError as exc:
			raise self._api_error(exc) from None
		except (OSError, ValueError, http.client.HTTPException) as exc:
			reason = getattr(exc, "reason", None) or exc
			raise NetworkError(f"{self.site} did not answer: {reason}") from None
		if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
			raise NetworkError(f"{self.site} did not answer like a Huf site.")
		return payload["data"]

	def _api_error(self, exc: urllib.error.HTTPError) -> ApiError:
		try:
			error = json.loads(_read(exc, MAX_ERROR_BYTES))["error"]
			code, message, details = error["code"], error["message"], error.get("details")
		except (OSError, ValueError, KeyError, TypeError):
			code, message, details = "http_error", f"{self.site} answered with HTTP {exc.code}.", None
		try:
			retry_after = float(exc.headers.get("Retry-After") or 0)
		except ValueError:
			retry_after = 0
		return ApiError(exc.code, code, message, details, retry_after)


def quote(value: str) -> str:
	return urllib.parse.quote(value, safe="")
