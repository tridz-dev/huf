"""Turn errors raised by Frappe before the v1 router runs into the v1 error envelope.

Frappe parses the request (JSON body, size limit, Authorization header) before any page
renderer is chosen, so a malformed body, an oversized body or a bad ``Authorization`` header
never reaches ``huf.api.v1.router``. The result is Frappe's own error payload (``exc_type`` and
``_server_messages``, or an HTML page) with codes such as 417. The ``after_request`` hook below
rewrites those responses, for ``/huf/api/v1`` paths only, into
``{"error": {"code", "message", "request_id"}}`` with a correct 4xx/5xx status.

Limits: failures that happen in the HTTP server before Frappe runs (a request line over
gunicorn's 4094 byte limit, a body the proxy drops) never reach this code.
"""

import json
import uuid

from huf.api.v1.errors import (
	ApiError,
	AuthenticationError,
	AuthorizationError,
	ConflictError,
	MethodNotAllowedError,
	NotFoundError,
	PayloadTooLargeError,
	RateLimitError,
	UnsupportedMediaTypeError,
	ValidationError,
	error_response,
)
from huf.api.v1.responses import version_headers

API_PATH_PREFIX = "/huf/api/v1"

_BY_STATUS = {
	400: ValidationError,
	401: AuthenticationError,
	403: AuthorizationError,
	404: NotFoundError,
	405: MethodNotAllowedError,
	409: ConflictError,
	413: PayloadTooLargeError,
	415: UnsupportedMediaTypeError,
	417: ValidationError,  # Frappe's status for an unparsable body
	429: RateLimitError,
}
_STATUS_OVERRIDE = {417: 400}

_MESSAGES = {
	400: "The request was invalid.",
	417: "The request body is not valid JSON.",
	413: "The request body is too large.",
}


def _is_api_path(path: str) -> bool:
	return path == API_PATH_PREFIX or path.startswith(API_PATH_PREFIX + "/")


def _already_envelope(raw: bytes) -> bool:
	try:
		body = json.loads(raw)
	except ValueError:
		return False
	error = body.get("error") if isinstance(body, dict) else None
	return isinstance(error, dict) and "code" in error and "message" in error


def _classify(status: int) -> tuple[int, ApiError]:
	cls = _BY_STATUS.get(status)
	if cls is None:
		cls = ValidationError if 400 <= status < 500 else ApiError
	exc = cls(_MESSAGES.get(status))
	return _STATUS_OVERRIDE.get(status, status if 400 <= status < 600 else exc.status_code), exc


def envelope_framework_errors(response=None, request=None, **_kwargs) -> None:
	"""``after_request`` hook: replace non-envelope error responses on v1 paths in place."""
	try:
		if response is None or request is None or not _is_api_path(request.path):
			return
		status = response.status_code
		if status < 400:
			return
		if response.direct_passthrough or _already_envelope(response.get_data()):
			return
		status, exc = _classify(status)
		body = error_response(exc, request_id=str(uuid.uuid4()))
		response.set_data(json.dumps(body))
		response.status_code = status
		response.headers["Content-Type"] = "application/json; charset=utf-8"
		for name, value in version_headers().items():
			response.headers[name] = value
		if isinstance(exc, RateLimitError):
			response.headers.setdefault("Retry-After", str(exc.retry_after))
	except Exception:
		# Never let the rewrite itself break the response it is repairing.
		pass
