"""Decision-specific v1 API error envelopes (contract 2.8)."""

from huf.api.v1.errors import ApiError
from huf.api.v1.errors import PayloadTooLargeError as _PayloadTooLargeError


#: Run statuses that mean the provider or its deployment failed (HTTP 502).
PROVIDER_FAILURES = frozenset(
	{"unavailable", "authentication_failed", "timeout", "invalid_response", "rate_limited", "throughput_budget_exhausted"}
)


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


# One conflict error for every Idempotency-Key check; kept importable from here for the decisions endpoints.
from huf.api.idempotency import IdempotencyConflictError  # noqa: E402,F401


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


def run_failure(result: dict) -> ApiError | None:
	"""The API error for a failed decision run, or None when the run succeeded or has a fallback.

	Every failure names the Decision Call (the audit row to open) in its message and in
	``error.details``; a provider error summary is added when the provider answered with one.
	"""
	if result.get("fallback_action"):
		return None
	status = result["status"]
	response = result.get("response") or {}
	call = result.get("decision_call")
	details = {"decision_call": call, "status": status}
	if response.get("error_code"):
		details["error_code"] = response["error_code"]
	if response.get("error_detail"):
		details["provider_error"] = response["error_detail"]
	suffix = f" Decision call: {call}." if call else ""
	if status in PROVIDER_FAILURES:
		message = f"The decision failed with status '{status}'."
		if details.get("provider_error"):
			message += f" Provider said: {details['provider_error']}."
		return DeploymentUnavailableError(message + suffix, details)
	if status == "failed":
		code = response.get("error_code") or "unknown"
		return DecisionFailedError(f"The decision failed ({code}).{suffix}", details)
	return None
