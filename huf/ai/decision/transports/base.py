"""Transport contract for Decision Deployment wire protocols (contract 2.1).

Every transport accepts and returns the canonical System One JSON payload.
Foreign wire formats are translated inside the transport, never in backends.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol


class TransportError(Exception):
	"""Raised by a transport for a failed provider call.

	``status`` is the HTTP status when there is one, ``code`` a stable machine id and
	``retryable`` tells the caller whether trying again later can help.
	"""

	def __init__(self, message: str = "", *, status: int | None = None, code: str = "transport_error", retryable: bool = False):
		super().__init__(message)
		self.status = status
		self.code = code
		self.retryable = retryable


# The concrete errors also derive from the builtin the Jev backend already maps
# (``TimeoutError``, ``ConnectionError``, ``PermissionError``) so the
# status mapping in ``backends/jev.py`` keeps working unchanged.


class TransportTimeout(TransportError, TimeoutError):
	def __init__(self, message: str = "transport timed out"):
		super().__init__(message, code="timeout", retryable=True)


class TransportUnavailable(TransportError, ConnectionError):
	def __init__(self, message: str = "transport unavailable", *, status: int | None = None):
		super().__init__(message, status=status, code="unavailable", retryable=True)


class TransportAuthError(TransportError, PermissionError):
	def __init__(self, message: str = "authentication failed", *, status: int | None = 401):
		super().__init__(message, status=status, code="auth_failed", retryable=False)


class TransportConfigError(TransportError, ValueError):
	"""Missing key, bad URL or invalid options. A ``ValueError`` so the loader skips the deployment."""

	def __init__(self, message: str = "invalid transport configuration"):
		super().__init__(message, code="config", retryable=False)


class TransportProtocolError(TransportError):
	"""The provider answered, but not in a shape the translator understands."""

	def __init__(self, message: str = "invalid provider response", *, status: int | None = None):
		super().__init__(message, status=status, code="invalid_response", retryable=False)


def classify_status(status: int) -> tuple[str, bool]:
	"""Map an HTTP status to ``(code, retryable)``."""
	if status in (401, 403):
		return "auth_failed", False
	if status == 408:
		return "timeout", True
	if status == 429:
		return "rate_limited", True
	if status >= 500:
		return "unavailable", True
	if status >= 400:
		return "bad_request", False
	return "ok", False


@dataclass(frozen=True)
class TransportInfo:
	id: str
	label: str
	default_endpoint_path: str
	available: bool
	unavailable_reason: str | None
	config_fields: list[dict]


class DecisionTransport(Protocol):
	info: ClassVar[TransportInfo]

	@classmethod
	def from_deployment(cls, deployment_doc, *, timeout: float, deadline: float | None) -> DecisionTransport: ...

	def __call__(self, payload: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]: ...

	def healthcheck(self) -> tuple[bool, str]: ...
