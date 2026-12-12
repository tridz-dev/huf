"""Single read point for the evaluation framework feature flag.

The flag lives on the Agent Settings single (``huf_evals_enabled``, default 0).
"""

import frappe
from frappe import _

FLAG_FIELD = "huf_evals_enabled"


def evals_enabled() -> bool:
	"""True when the evaluation framework is switched on for this site."""
	try:
		return bool(int(frappe.db.get_single_value("Agent Settings", FLAG_FIELD) or 0))
	except Exception:  # noqa: BLE001
		# Column missing before migrate, or no DB: fail closed.
		return False


def require_evals_enabled() -> None:
	if not evals_enabled():
		frappe.throw(_("Evaluations are not enabled on this site."), frappe.PermissionError)
