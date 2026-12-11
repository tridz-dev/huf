"""Move pre-outcome DeskAI approval rows onto the Applied/Invalidated/Expired lifecycle.

Before outcomes existed, a committed ``Claimed`` row was a completed apply (a failed apply
rolled the claim back) EXCEPT for voice revocation, which also wrote ``Claimed`` to consume
pending approvals. Both look identical, so the rule is:

* Non-voice key (anything not ``voice:<session>:<call>``): Applied. Only the confirm route
  could have claimed it.
* Voice key: Applied only when there is evidence of a write, meaning the target still
  exists and its ``modified`` differs from the approval's ``expected_revision``.
  Otherwise (target untouched, missing, or unreadable) it is not provably applied and is
  recorded as Invalidated, the conservative outcome.

Only rows still in ``Claimed`` are touched, so re-running is a no-op.
"""

import time

import frappe

DOCTYPE = "Huf DeskAI Action Approval"
VOICE_PREFIX = "voice:"


def classify_claimed(row, current_modified) -> str:
	"""Return the new status for a legacy Claimed row."""
	if not str(row.get("idempotency_key") or "").startswith(VOICE_PREFIX):
		return "Applied"
	if current_modified is not None and str(current_modified) != str(row.get("expected_revision")):
		return "Applied"
	return "Invalidated"


def execute():
	if not frappe.db.exists("DocType", DOCTYPE) or not frappe.db.has_column(DOCTYPE, "applied_on"):
		return
	rows = frappe.db.sql(
		"select name, idempotency_key, target_doctype, target_name, expected_revision "  # noqa: S608
		f"from `tab{DOCTYPE}` where status='Claimed'",
		as_dict=True,
	)
	for row in rows:
		modified = None
		if str(row.get("idempotency_key") or "").startswith(VOICE_PREFIX):
			try:
				modified = frappe.db.get_value(row["target_doctype"], row["target_name"], "modified")
			except Exception:  # noqa: BLE001
				modified = None
		if classify_claimed(row, modified) == "Applied":
			frappe.db.sql(
				f"update `tab{DOCTYPE}` set status='Applied', applied_on=modified where name=%s and status='Claimed'",  # noqa: S608
				row["name"],
			)
		else:
			frappe.db.sql(
				f"update `tab{DOCTYPE}` set status='Invalidated' where name=%s and status='Claimed'",  # noqa: S608
				row["name"],
			)
	frappe.db.sql(
		f"update `tab{DOCTYPE}` set status='Expired' where status='Pending' and expires_at < %s",  # noqa: S608
		int(time.time()),
	)
