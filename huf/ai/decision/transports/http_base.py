"""Shared HTTP machinery for decision transports.

Settings resolution (base URL, endpoint, key, timeout, retries), the retrying JSON POST and a
``HttpTransportBase`` that concrete wire adapters subclass by overriding ``encode`` / ``decode``.
The canonical payload is System One JSON; an adapter for a foreign wire translates inside
``encode`` / ``decode`` and never leaks that format to backends.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, ClassVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPHandler, HTTPRedirectHandler, HTTPSHandler, Request, build_opener, urlopen

from huf.ai.decision.transports.base import (
	TransportConfigError,
	TransportInfo,
	TransportProtocolError,
	TransportTimeout,
	TransportUnavailable,
)

#: Used only when neither the caller's timeout budget nor the provider's timeout_seconds
#: resolves to a usable (positive) value.
FALLBACK_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_RETRIES = 2
BACKOFF_BASE_SECONDS = 0.5
BACKOFF_MAX_SECONDS = 8.0
USER_AGENT = "HUF-Decision-Runtime/1.0"

#: Non-secret options a deployment may carry in ``transport_config_json``.
ALLOWED_CONFIG_KEYS = frozenset(
	{"auth_header", "auth_scheme", "headers", "model_field", "require_key", "max_retries", "litellm_model"}
)
_HEADER_NAME = re.compile(r"^[A-Za-z0-9-]+$")
_LOCAL_PLACEHOLDER_KEY = "not-needed"
_SECRET_NAME = re.compile(r"(?i)key|secret|token|password|authorization")


def parse_transport_config(raw: Any) -> dict[str, Any]:
	"""Validate ``transport_config_json`` (JSON text, mapping or empty) and return a plain dict.

	Raises:
		TransportConfigError: not an object, unknown key, wrong value type, or a header that
			looks like it carries a secret (secrets live in the AI Provider password field).
	"""
	if raw in (None, "", {}):
		return {}
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError as exc:
			raise TransportConfigError("transport_config_json is not valid JSON") from exc
	if not isinstance(raw, Mapping):
		raise TransportConfigError("transport_config_json must be a JSON object")
	config = dict(raw)
	unknown = sorted(set(config) - ALLOWED_CONFIG_KEYS)
	if unknown:
		raise TransportConfigError(f"transport_config_json has unsupported keys: {', '.join(unknown)}")
	for key in ("auth_header", "auth_scheme", "model_field", "litellm_model"):
		if key in config and not isinstance(config[key], str):
			raise TransportConfigError(f"transport_config_json.{key} must be a string")
	if "auth_header" in config and not _HEADER_NAME.match(config["auth_header"]):
		raise TransportConfigError("transport_config_json.auth_header is not a valid header name")
	if "require_key" in config and not isinstance(config["require_key"], bool):
		raise TransportConfigError("transport_config_json.require_key must be true or false")
	if "max_retries" in config:
		value = config["max_retries"]
		if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 10:
			raise TransportConfigError("transport_config_json.max_retries must be an integer from 0 to 10")
	headers = config.get("headers")
	if headers is not None:
		if not isinstance(headers, Mapping):
			raise TransportConfigError("transport_config_json.headers must be an object")
		for name, value in headers.items():
			if not isinstance(name, str) or not _HEADER_NAME.match(name):
				raise TransportConfigError(f"Invalid header name in transport_config_json: {name!r}")
			if _SECRET_NAME.search(name):
				raise TransportConfigError(
					f"Header {name!r} looks like a credential; store keys on the AI Provider instead"
				)
			if not isinstance(value, str) or "\n" in value or "\r" in value:
				raise TransportConfigError(f"Header {name!r} must have a single-line string value")
		config["headers"] = dict(headers)
	return config


@dataclass(frozen=True)
class HttpSettings:
	url: str
	headers: Mapping[str, str]
	timeout: float
	max_retries: int
	deadline: float | None = None
	model: str | None = None
	config: Mapping[str, Any] = field(default_factory=dict)
	#: Local providers may reach private addresses; everyone else is pinned to a public IP.
	allow_private: bool = False

	def __repr__(self) -> str:  # never expose credentials through logs or tracebacks
		return f"HttpSettings(url={self.url!r}, headers=<{len(self.headers)} masked>, timeout={self.timeout!r})"


def resolve_settings(
	deployment_doc,
	*,
	timeout: float,
	deadline: float | None,
	default_endpoint_path: str,
	auth_header: str = "Authorization",
	auth_scheme: str = "Bearer",
	require_key: bool = True,
) -> HttpSettings:
	"""Resolve URL, headers, timeout and retries for one Decision Deployment.

	Base URL order: ``base_url_override`` > ``AI Provider.api_base_url`` > catalog default.
	Endpoint order: deployment ``endpoint_path`` > catalog entry > ``default_endpoint_path``.
	Options in ``transport_config_json`` override the keyword defaults.

	Raises:
		TransportConfigError (a ``ValueError``): no usable URL, no API key, or invalid options.
		frappe.ValidationError: the URL fails ``validate_api_base_url``.
	"""
	import frappe

	from huf.ai.provider_security import validate_api_base_url

	provider_doc = frappe.get_doc("AI Provider", deployment_doc.provider)
	config = parse_transport_config(getattr(deployment_doc, "transport_config_json", None))
	auth_header = config.get("auth_header", auth_header)
	auth_scheme = config.get("auth_scheme", auth_scheme)
	is_local = bool(getattr(provider_doc, "is_local_llm", False))

	full_url = _resolve_url(provider_doc, deployment_doc, default_endpoint_path)
	validate_api_base_url(full_url, allow_private=is_local)

	api_key = provider_doc.get_password("api_key", raise_exception=False)
	needs_key = config.get("require_key", require_key)
	if is_local and api_key == _LOCAL_PLACEHOLDER_KEY:
		# AI Provider stores a stand-in for keyless local endpoints; it is not a credential, so send none.
		api_key, needs_key = None, False
	if not needs_key and not is_local:
		raise TransportConfigError("require_key=false is only allowed for local LLM providers")
	if needs_key and not api_key:
		raise TransportConfigError(f"AI Provider {provider_doc.name!r} has no API key configured")

	headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
	headers.update(config.get("headers") or {})
	if api_key:
		headers[auth_header] = f"{auth_scheme} {api_key}".strip()

	max_retries = config.get("max_retries")
	if max_retries is None:
		max_retries = _resolve_max_retries(deployment_doc)
	return HttpSettings(
		url=full_url,
		headers=headers,
		timeout=_resolve_timeout(provider_doc, deployment_doc, timeout),
		max_retries=max_retries,
		deadline=deadline,
		model=getattr(deployment_doc, "provider_model_id", None),
		config=config,
		allow_private=is_local,
	)


def _resolve_url(provider_doc, deployment_doc, default_endpoint_path: str) -> str:
	from huf.ai.decision import catalog

	brand = getattr(provider_doc, "provider_brand", None)
	model_id = getattr(deployment_doc, "provider_model_id", None)
	catalog_key = getattr(deployment_doc, "catalog_key", None)
	new_entry = catalog.get_catalog_entry(catalog_key) if catalog_key else None
	entry = catalog.get_entry(brand, model_id)
	base_url = (
		getattr(deployment_doc, "base_url_override", None)
		or getattr(provider_doc, "api_base_url", None)
		or (new_entry.default_base_url if new_entry else None)
		or (entry.base_url if entry else None)
		or catalog.brand_default_base_url(brand)
	)
	if not base_url:
		raise TransportConfigError(
			f"AI Provider {getattr(provider_doc, 'name', '?')!r} has no API Base URL and no "
			f"catalog default for brand {brand!r}"
		)
	endpoint_path = (
		getattr(deployment_doc, "endpoint_path", None)
		or (new_entry.endpoint_path if new_entry else None)
		or (entry.endpoint_path if entry else None)
		or default_endpoint_path
	)
	if not endpoint_path.startswith("/"):
		endpoint_path = f"/{endpoint_path}"
	return f"{base_url.rstrip('/')}{endpoint_path}"


def _resolve_timeout(provider_doc, deployment_doc, timeout: float) -> float:
	candidates = [timeout]
	latency_budget_ms = getattr(deployment_doc, "latency_budget_ms", None)
	if latency_budget_ms:
		candidates.append(latency_budget_ms / 1000.0)
	provider_timeout = getattr(provider_doc, "timeout_seconds", None)
	if provider_timeout:
		candidates.append(provider_timeout)
	positive = [value for value in candidates if value and value > 0]
	if not positive:
		return FALLBACK_TIMEOUT_SECONDS
	return min(positive)


def _remaining_time(deadline: float | None, fallback: float | None = None) -> float:
	"""Seconds left until a ``time.monotonic()`` deadline (clamped at 0); ``fallback`` when unset."""
	if deadline is None:
		return fallback if fallback is not None else float("inf")
	return max(0.0, deadline - time.monotonic())


def _resolve_max_retries(deployment_doc) -> int:
	metadata_raw = getattr(deployment_doc, "provider_metadata_json", None)
	if not metadata_raw:
		return DEFAULT_MAX_RETRIES
	try:
		metadata = json.loads(metadata_raw) if isinstance(metadata_raw, str) else metadata_raw
	except (TypeError, ValueError):
		return DEFAULT_MAX_RETRIES
	if not isinstance(metadata, Mapping):
		return DEFAULT_MAX_RETRIES
	max_retries = metadata.get("max_retries")
	if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
		return DEFAULT_MAX_RETRIES
	return max_retries


def _backoff_delay(attempt: int) -> float:
	return min(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)), BACKOFF_MAX_SECONDS)


def _decode_body(raw_body: bytes) -> Mapping[str, Any]:
	try:
		body = json.loads(raw_body.decode("utf-8"))
	except (ValueError, UnicodeDecodeError):
		return {}
	return body if isinstance(body, Mapping) else {}


MAX_RETRY_AFTER_SECONDS = 3600


def parse_retry_after(value) -> int | None:
	"""Seconds from a Retry-After header (delta-seconds or HTTP date); clamped, None if unusable."""
	if value is None:
		return None
	text = str(value).strip()
	if not text:
		return None
	try:
		seconds = float(text)
	except ValueError:
		try:
			from email.utils import parsedate_to_datetime

			parsed = parsedate_to_datetime(text)
			seconds = (parsed - datetime.now(parsed.tzinfo or timezone.utc)).total_seconds()
		except (TypeError, ValueError):
			return None
	if seconds != seconds or seconds <= 0:
		return None
	return min(int(seconds + 0.999), MAX_RETRY_AFTER_SECONDS)


def _checked_connect(conn) -> None:
	from huf.ai.provider_security import resolve_public_address

	ip = resolve_public_address(conn.host, conn.port)
	return socket.create_connection((ip, conn.port), conn.timeout, conn.source_address)


class _PinnedHTTPConnection(http.client.HTTPConnection):
	def connect(self):
		self.sock = _checked_connect(self)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
	def connect(self):
		sock = _checked_connect(self)
		self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def build_pinned_opener():
	"""An opener that resolves each host once, rejects non-public addresses and connects to that IP.

	Applies to redirects too, since every new connection goes through the same check.
	TLS still verifies the certificate against the original hostname.
	"""
	return _opener_with(_PinnedHTTPConnection, _PinnedHTTPSConnection)


class _NoLoopbackRedirect(HTTPRedirectHandler):
	"""Refuse redirects to loopback names: the save-time loopback exemption covers only the configured URL."""

	def redirect_request(self, req, fp, code, msg, headers, newurl):
		from huf.ai.provider_security import PrivateAddressError, is_loopback_host

		if is_loopback_host(urlparse(newurl).hostname or ""):
			raise PrivateAddressError("redirect to a loopback address refused")
		return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener_with(http_cls, https_cls):
	class _H(HTTPHandler):
		def http_open(self, req):
			return self.do_open(http_cls, req)

	class _S(HTTPSHandler):
		def https_open(self, req):
			return self.do_open(https_cls, req, context=self._context)

	return build_opener(_H(), _S(), _NoLoopbackRedirect()).open


def _default_opener(settings: HttpSettings):
	"""The opener used when the caller injects none: plain ``urlopen`` for local providers, else pinned."""
	return urlopen if settings.allow_private else build_pinned_opener()


def _error_summary(status: int, exc: HTTPError, request_headers: Mapping[str, str]) -> dict[str, str]:
	"""``{"error_summary": ...}`` from an HTTP error body (never raises; the body is size-bounded)."""
	from huf.ai.decision.transports.error_summary import MAX_BODY_BYTES, summarize_http_error

	try:
		raw = exc.read(MAX_BODY_BYTES)
	except Exception:
		raw = b""
	return {"error_summary": summarize_http_error(status, raw, request_headers)}


def post_json(settings: HttpSettings, body: Mapping[str, Any], *, opener=None, sleep=None) -> tuple[int, Mapping[str, Any]]:
	"""POST ``body`` as JSON; retry 5xx with backoff inside the deadline; return ``(status, body)``.

	4xx (including 429) and exhausted 5xx come back as ``(status, {"error_summary": ...})``, a
	short sanitised provider message (a 429 carrying a Retry-After header returns only
	``"retry_after": seconds``): cool-down on 429 is the
	deployment loader's job. Socket timeouts raise ``TransportTimeout`` and connection errors
	``TransportUnavailable``.
	"""
	from huf.ai.provider_security import PrivateAddressError

	request_opener = opener or _default_opener(settings)
	data = json.dumps(body, ensure_ascii=False).encode("utf-8")
	attempt = 0
	while True:
		remaining = _remaining_time(settings.deadline, settings.timeout)
		attempt_timeout = remaining if settings.deadline is not None else settings.timeout
		request = Request(settings.url, data=data, headers=dict(settings.headers), method="POST")
		try:
			with request_opener(request, timeout=attempt_timeout) as response:
				status = int(response.status)
				raw_body = response.read()
		except HTTPError as exc:
			try:
				status = int(exc.code)
				retry_after = parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None)
				summary = _error_summary(status, exc, settings.headers)
			finally:
				exc.close()
			if status == 429 and retry_after:
				return status, {"retry_after": retry_after}
			if status >= 500 and attempt < settings.max_retries:
				backoff = _backoff_delay(attempt + 1)
				if settings.deadline is None or _remaining_time(settings.deadline) > backoff:
					attempt += 1
					(sleep or time.sleep)(backoff)
					continue
			return status, summary
		except TimeoutError as exc:
			raise TransportTimeout("transport timed out") from exc
		except PrivateAddressError as exc:
			raise TransportConfigError(str(exc)) from exc
		except URLError as exc:
			if isinstance(exc.reason, TimeoutError):
				raise TransportTimeout("transport timed out") from exc
			raise TransportUnavailable("transport unavailable") from exc
		return status, _decode_body(raw_body)


class HttpTransportBase:
	"""``DecisionTransport`` over HTTP JSON. Subclasses set ``info`` and override ``encode``/``decode``."""

	info: ClassVar[TransportInfo]
	default_endpoint_path: ClassVar[str] = "/v1/systemone"

	def __init__(self, settings: HttpSettings, *, opener=None, sleep=None):
		self.settings = settings
		self._opener = opener
		self._sleep = sleep

	@classmethod
	def from_deployment(cls, deployment_doc, *, timeout: float, deadline: float | None = None, opener=None, sleep=None):
		settings = resolve_settings(
			deployment_doc,
			timeout=timeout,
			deadline=deadline,
			default_endpoint_path=cls.default_endpoint_path,
		)
		return cls(settings, opener=opener, sleep=sleep)

	def encode(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
		return payload

	def decode(self, status: int, body: Mapping[str, Any], payload: Mapping[str, Any]) -> Mapping[str, Any]:
		return body

	def __call__(self, payload: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]:
		status, body = post_json(self.settings, self.encode(payload), opener=self._opener, sleep=self._sleep)
		if 200 <= status < 300:
			try:
				body = self.decode(status, body, payload)
			except TransportProtocolError:
				# (2xx, {}) lets the backend report INVALID_RESPONSE rather than UNAVAILABLE.
				return status, {}
		return status, body

	def healthcheck(self) -> tuple[bool, str]:
		probe = {
			"model": self.settings.model,
			"state": "health check",
			"questions": {"ping": {"type": "noul", "instructions": "Is this a health check message?"}},
		}
		try:
			status, body = self(probe)
		except TransportTimeout:
			return False, "timeout"
		except TransportUnavailable:
			return False, "unavailable"
		except Exception as exc:  # no key material can be in these messages
			return False, f"error: {type(exc).__name__}"
		if status in (401, 403):
			return False, f"authentication failed (HTTP {status})"
		if not 200 <= status < 300:
			return False, f"HTTP {status}"
		if not body.get("answers"):
			return False, "unexpected response shape"
		return True, "ok"
