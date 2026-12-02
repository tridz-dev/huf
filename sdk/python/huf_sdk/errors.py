"""Typed error hierarchy mapped from the v1 error envelope."""

from __future__ import annotations


class HufError(Exception):
    """Base class for every error raised by the SDK."""


class HufConnectionError(HufError):
    """Network-level failure (DNS, connect, timeout) after retries."""


class HufStreamError(HufError):
    """A stream ended with a failure event."""


class HufVersionError(HufError):
    """Server API major version is incompatible with this SDK."""


class HufApiError(HufError):
    status: int
    code: str
    request_id: str | None
    retry_after: float | None

    def __init__(self, status: int, code: str, message: str, request_id: str | None = None,
                 retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        self.retry_after = retry_after

    def __str__(self) -> str:
        return f"[{self.status} {self.code}] {self.message}"


class AuthenticationError(HufApiError): ...
class PermissionDeniedError(HufApiError): ...
class NotFoundError(HufApiError): ...
class ValidationError(HufApiError): ...
class ConflictError(HufApiError): ...


class RateLimitError(HufApiError): ...


class ServerError(HufApiError): ...


_BY_STATUS = {
    400: ValidationError, 401: AuthenticationError, 403: PermissionDeniedError,
    404: NotFoundError, 409: ConflictError, 422: ValidationError, 429: RateLimitError,
}


def error_from_response(status: int, body: object, headers: dict | None = None) -> HufApiError:
    code, message, request_id = "http_error", f"HTTP {status}", None
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        err = body["error"]
        code = err.get("code") or code
        message = err.get("message") or message
        request_id = err.get("request_id")
    retry_after = None
    ra = (headers or {}).get("retry-after")
    try:
        retry_after = float(ra) if ra is not None else None
    except ValueError:
        retry_after = None
    cls = _BY_STATUS.get(status) or (ServerError if status >= 500 else HufApiError)
    return cls(status, code, message, request_id, retry_after)
