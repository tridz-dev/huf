"""Decision-specific v1 API error envelopes (contract 2.8)."""

from huf.api.v1.errors import ApiError
from huf.api.v1.errors import PayloadTooLargeError as _PayloadTooLargeError


class NotImplementedApiError(ApiError):
	status_code = 501
	code = "not_implemented"
	default_message = "This Decision Runtime endpoint is not implemented yet."


class DecisionRuntimeDisabledError(ApiError):
	status_code = 503
	code = "decision_runtime_disabled"
	default_message = "The decision runtime is disabled."


class PolicyNotFoundError(ApiError):
	status_code = 404
	code = "policy_not_found"
	default_message = "The decision policy was not found."


class ApiAccessDeniedError(ApiError):
	status_code = 403
	code = "api_access_denied"
	default_message = "This policy does not allow API access."


class ScopeMissingError(ApiError):
	status_code = 403
	code = "scope_missing"
	default_message = "This API key does not have the required scope."


class IdempotencyConflictError(ApiError):
	status_code = 409
	code = "idempotency_conflict"
	default_message = "This Idempotency-Key was already used with a different request."


class DeploymentUnavailableError(ApiError):
	status_code = 502
	code = "deployment_unavailable"
	default_message = "The decision deployment is unavailable."


class InvalidRequestError(ApiError):
	status_code = 422
	code = "invalid_request"
	default_message = "The request body is invalid."


class DecisionFailedError(ApiError):
	status_code = 422
	code = "decision_failed"
	default_message = "The decision could not be completed."


class PayloadTooLargeError(_PayloadTooLargeError):
	"""413 payload_too_large (shared with the framework-error mapping)."""
