"""Errors raised by the config engine's saved plans and bundle revisions."""

from huf.api.v1.errors import ConflictError, NotFoundError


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
