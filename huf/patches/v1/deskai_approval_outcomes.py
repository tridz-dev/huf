"""Move pre-outcome DeskAI approval rows onto the Applied/Expired lifecycle."""

import time

import frappe

DOCTYPE = "Huf DeskAI Action Approval"


def execute():
	if not frappe.db.exists("DocType", DOCTYPE) or not frappe.db.has_column(DOCTYPE, "applied_on"):
		return
	# Before outcomes existed, a committed Claimed row was a completed apply (a failed apply
	# rolled the claim back). Record it as Applied at its last modification.
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set status='Applied', applied_on=modified where status='Claimed'"  # noqa: S608
	)
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set status='Expired' where status='Pending' and expires_at < %s",  # noqa: S608
		int(time.time()),
	)
