"""Optional LiteLLM SDK transport. ``litellm`` is imported lazily and only here.

``available`` is False when the package is missing or older than 1.104.3 (the first release
with ``litellm.systemone``). Removing this file or uninstalling litellm never breaks import,
install, migrate or any other feature: the registry reports the transport as unavailable.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Mapping
from typing import Any, ClassVar

from huf.ai.decision.transports.base import (
	TransportAuthError,
	TransportConfigError,
	TransportError,
	TransportInfo,
	TransportTimeout,
	TransportUnavailable,
)

MIN_VERSION = (1, 104, 3)


def parse_version(text: str) -> tuple[int, ...]:
	"""``"1.83.0"`` -> ``(1, 83, 0)``; suffixes such as ``.dev1`` or ``rc1`` are ignored."""
	parts = []
	for piece in str(text).split("."):
		match = re.match(r"\d+", piece)
		if not match:
			break
		parts.append(int(match.group()))
	return tuple(parts)


def _probe() -> tuple[bool, str | None]:
	try:
		if importlib.util.find_spec("litellm") is None:
			return False, "litellm is not installed (pip install 'huf[decision-litellm]')"
		from importlib.metadata import version

		found = parse_version(version("litellm"))
	except Exception as exc:
		return False, f"litellm probe failed ({type(exc).__name__})"
	if found < MIN_VERSION:
		have = ".".join(map(str, found))
		need = ".".join(map(str, MIN_VERSION))
		return False, f"litellm {have} < {need}"
	return True, None


class _LazyInfo:
	"""Class-level descriptor so ``info`` reflects the install state at access time."""

	def __get__(self, obj, owner) -> TransportInfo:
		available, reason = _probe()
		return TransportInfo(
			id="litellm_sdk",
			label="LiteLLM SDK (in-process)",
			default_endpoint_path="",
			available=available,
			unavailable_reason=reason,
			config_fields=[
				{"fieldname": "base_url", "label": "API base (optional)", "fieldtype": "Data", "required": False, "secret": False},
				{"fieldname": "api_key", "label": "API key", "fieldtype": "Password", "required": False, "secret": True},
			],
		)


_STATUS_BY_EXCEPTION = {"AuthenticationError": 401, "PermissionDeniedError": 403, "RateLimitError": 429, "BadRequestError": 400}


class LiteLLMSDKTransport:
	info: ClassVar[TransportInfo] = _LazyInfo()  # type: ignore[assignment]

	def __init__(self, *, model: str, api_key: str | None, api_base: str | None, timeout: float):
		self.model, self.api_key, self.api_base, self.timeout = model, api_key, api_base, timeout

	def __repr__(self) -> str:
		return f"LiteLLMSDKTransport(model={self.model!r})"

	@classmethod
	def from_deployment(cls, deployment_doc, *, timeout: float, deadline: float | None = None):
		available, reason = _probe()
		if not available:
			raise TransportConfigError(f"litellm_sdk unavailable: {reason}")
		import frappe

		from huf.ai.decision.transports.http_base import parse_transport_config

		provider = frappe.get_doc("AI Provider", deployment_doc.provider)
		config = parse_transport_config(getattr(deployment_doc, "transport_config_json", None))
		model = config.get("litellm_model") or deployment_doc.provider_model_id
		if not model:
			raise TransportConfigError("litellm_sdk needs a model id")
		return cls(
			model=model,
			api_key=provider.get_password("api_key", raise_exception=False),
			api_base=getattr(deployment_doc, "base_url_override", None) or getattr(provider, "api_base_url", None),
			timeout=timeout,
		)

	def __call__(self, payload: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]:
		import litellm  # lazy: only this file may import litellm

		try:
			result = litellm.systemone(
				model=self.model,
				state=payload.get("state"),
				questions=payload.get("questions"),
				api_key=self.api_key,
				api_base=self.api_base,
				timeout=self.timeout,
			)
		except Exception as exc:
			if type(exc).__name__ == "RateLimitError":
				# Same contract as the HTTP transports: 429 comes back as a status so the
				# backend reports RATE_LIMITED and the cool-down logic applies.
				retry_after = _retry_after_of(exc)
				return 429, ({"retry_after": retry_after} if retry_after else {})
			raise _map_exception(exc) from None
		body = result.model_dump() if hasattr(result, "model_dump") else result
		return 200, body if isinstance(body, Mapping) else {}

	def healthcheck(self) -> tuple[bool, str]:
		try:
			status, body = self(
				{"model": self.model, "state": "health check", "questions": {"ping": {"type": "noul", "instructions": "Is this a health check?"}}}
			)
		except TransportError as exc:
			return False, exc.code
		return (status == 200 and bool(body.get("answers")), "ok")


def _retry_after_of(exc: Exception) -> int | None:
	"""Best-effort Retry-After (seconds) from a litellm exception's response headers."""
	from huf.ai.decision.transports.http_base import parse_retry_after

	headers = getattr(getattr(exc, "response", None), "headers", None)
	try:
		return parse_retry_after(headers.get("retry-after") if headers else None)
	except Exception:
		return None


def _map_exception(exc: Exception) -> TransportError:
	"""Map litellm exceptions by class name so no litellm symbol is imported at module scope."""
	name = type(exc).__name__
	if name in ("AuthenticationError", "PermissionDeniedError"):
		return TransportAuthError(name, status=_STATUS_BY_EXCEPTION[name])
	if name == "Timeout":
		return TransportTimeout(name)
	if name in ("APIConnectionError", "ServiceUnavailableError", "InternalServerError"):
		return TransportUnavailable(name)
	if name == "RateLimitError":
		return TransportError(name, status=429, code="rate_limited", retryable=True)
	if name == "BadRequestError":
		return TransportError(name, status=400, code="bad_request", retryable=False)
	return TransportUnavailable(name)
