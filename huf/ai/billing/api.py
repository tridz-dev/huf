# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Billing reconciliation API (System Manager only). The admin key is never returned."""

import frappe
from frappe import _

from huf.ai.billing import reconcile, sync


def _require_enabled():
	if not sync.is_enabled():
		frappe.throw(_("Billing reconciliation is turned off in Agent Settings."))


@frappe.whitelist()
def get_billing_reconciliation(from_date=None, to_date=None, group_by: str = "day_model") -> dict:
	"""Estimated vs billed per day/model, with coverage and display-only calibration hints."""
	frappe.only_for("System Manager")
	accounts = frappe.get_all(
		"AI Billing Account",
		fields=["name", "provider", "billing_api", "enabled", "last_synced_at", "last_sync_status", "last_sync_error"],
	)
	if not sync.is_enabled():
		return {"enabled": False, "accounts": accounts}
	today = frappe.utils.getdate(frappe.utils.today())
	to_date = to_date or today
	from_date = from_date or frappe.utils.add_days(today, -30)
	result = reconcile.get_reconciliation(from_date, to_date, group_by)
	result.update({"enabled": True, "accounts": accounts})
	return result


@frappe.whitelist(methods=["POST"])
def sync_billing_now(account: str | None = None) -> dict:
	"""Pull billed cost now for one account, or every enabled account."""
	frappe.only_for("System Manager")
	_require_enabled()
	if account:
		return {"accounts": [sync.sync_account(account)]}
	return sync.sync_all_accounts()


@frappe.whitelist(methods=["POST"])
def test_billing_account(account: str) -> dict:
	"""Check an account's key and settings with a one-day fetch; saves nothing.

	Works with reconciliation turned off, so a key can be verified before enabling the sync.
	"""
	frappe.only_for("System Manager")
	return sync.test_account(account)
