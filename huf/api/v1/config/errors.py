"""Errors raised by the config engine's saved plans and bundle revisions."""

from huf.api.v1.errors import ConflictError, NotFoundError, ValidationError


class PlanStaleError(ConflictError):
	code = "plan_stale"
	default_message = "Live state changed since this plan was made. Plan again and review the new diff."


class PlanNotFoundError(NotFoundError):
	code = "plan_not_found"
	default_message = "This plan_id is unknown or has expired. Plan again."


class RevisionConflictError(ConflictError):
	code = "revision_conflict"
	default_message = "The bundle moved to a newer revision than the one this request expected."


class BundleBusyError(ConflictError):
	code = "bundle_busy"
	default_message = "Another apply is running on this bundle. Retry shortly."


class BundleOwnershipError(ValidationError):
	"""A resource recorded under another bundle; only an explicit `takeover` moves it (Q-49b)."""

	code = "owned_by_other_bundle"
	default_message = "This resource belongs to another bundle. Send takeover to move it to this bundle."


class SecretRefError(ValidationError):
	"""A `secretRef` cannot be resolved (unknown, expired, already used, someone else's). `code` says which."""

	def __init__(self, message: str | None = None, code: str = "secret_ref_invalid", details: dict | None = None):
		self.code = code
		super().__init__(message, details)


class GraphHostError(ValidationError):
	"""A WhatsApp Graph API address that the site does not allow (sandbox hosts are an operator allowlist)."""

	code = "sandbox_host_not_allowed"
	default_message = "This Graph API address is not on the site's sandbox allowlist."


class RefusedError(ValidationError):
	"""A service-layer refusal passed through with its own code (for example `no_target` from the solutions API)."""

	def __init__(self, message: str | None = None, code: str = "validation_error", details: dict | None = None):
		self.code = code
		super().__init__(message, details)
