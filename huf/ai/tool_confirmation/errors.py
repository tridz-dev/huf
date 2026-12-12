"""Error types raised by the confirm-before-send flow."""

import frappe


class ConfirmationError(frappe.ValidationError):
	code = "confirmation_error"
	http_status_code = 400

	def __init__(self, message=""):
		super().__init__(f"{self.code}: {message}" if message else self.code)


def _err(code: str, status: int, base=ConfirmationError):
	return type(code, (base,), {"code": code, "http_status_code": status})


NotFound = _err("confirmation_not_found", 404)
Forbidden = _err("confirmation_forbidden", 403)
Expired = _err("confirmation_expired", 410)
AlreadyDecided = _err("confirmation_already_decided", 409)
ArgsChanged = _err("confirmation_args_changed", 409)
RoleDenied = _err("confirmation_role_denied", 403)
SummaryUnresolved = _err("confirmation_summary_unresolved", 400)
ExecutionFailed = _err("confirmation_execution_failed", 500)
