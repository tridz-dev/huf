"""Error types and error-envelope helpers for the Huf public developer API (v1).

All handlers should raise an `ApiError` subclass on failure; the router
catches these and converts them to the stable JSON error envelope via
`error_response`.
"""

from contextlib import contextmanager
from typing import Optional

import frappe


class ApiError(Exception):
	"""Base class for all v1 API errors.

	Subclasses set `status_code` and `code` as class attributes; `message`
	can be overridden per-instance.
	"""

	status_code = 500
	code = "internal_error"
	default_message = "An unexpected error occurred."
	#: Optional machine-readable context rendered as `error.details` (never credentials).
	details: Optional[dict] = None

	def __init__(self, message: Optional[str] = None, details: Optional[dict] = None):
		self.message = message or self.default_message
		if details:
			self.details = details
		super().__init__(self.message)


class AuthenticationError(ApiError):
	status_code = 401
	code = "authentication_required"
	default_message = "Authentication is required to access this resource."


class AuthorizationError(ApiError):
	status_code = 403
	code = "authorization_failed"
	default_message = "You are not permitted to access this resource."


class NotFoundError(ApiError):
	status_code = 404
	code = "not_found"
	default_message = "The requested resource was not found."


class ValidationError(ApiError):
	status_code = 400
	code = "validation_error"
	default_message = "The request was invalid."


class RateLimitError(ApiError):
	status_code = 429
	code = "rate_limited"
	default_message = "Too many requests. Please try again later."

	def __init__(self, message: Optional[str] = None, retry_after: int = 60):
		super().__init__(message)
		self.retry_after = retry_after


class ConflictError(ApiError):
	status_code = 409
	code = "conflict"
	default_message = "The request could not be completed due to a conflict with the current state."


class MethodNotAllowedError(ApiError):
	status_code = 405
	code = "method_not_allowed"
	default_message = "This method is not allowed for the requested resource."


class PayloadTooLargeError(ApiError):
	status_code = 413
	code = "payload_too_large"
	default_message = "The request body is too large."


class UnsupportedMediaTypeError(ApiError):
	status_code = 415
	code = "unsupported_media_type"
	default_message = "The request body must be sent as application/json."


def error_response(exc: ApiError, request_id: Optional[str] = None) -> dict:
	"""Build the stable JSON error envelope for an `ApiError`.

	Shape: `{"error": {"code": ..., "message": ..., "request_id": ...}}`, plus an optional
	`details` object when the error carries context.
	"""
	error = {
		"code": exc.code,
		"message": exc.message,
		"request_id": request_id,
	}
	if exc.details:
		error["details"] = exc.details
	return {"error": error}


def _plain_message(exc: Exception, default: str) -> str:
	text = frappe.utils.strip_html(str(exc)).strip() if str(exc) else ""
	return text or default


@contextmanager
def frappe_errors():
	"""Translate Frappe exceptions raised by the wrapped code into ApiErrors."""
	try:
		yield
	except (frappe.PermissionError, frappe.AuthenticationError) as exc:
		raise AuthorizationError(_plain_message(exc, "Not permitted.")) from exc
	except frappe.DuplicateEntryError as exc:
		raise ConflictError("A record with this name already exists.") from exc
	except frappe.DoesNotExistError as exc:
		raise NotFoundError(_plain_message(exc, "Not found.")) from exc
	except frappe.RateLimitExceededError as exc:
		raise RateLimitError() from exc
	except frappe.ValidationError as exc:
		raise ValidationError(_plain_message(exc, "The request was invalid.")) from exc
