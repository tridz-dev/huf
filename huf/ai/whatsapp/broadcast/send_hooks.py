# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``whatsapp_broadcast_send_guard``: an external app's say over a broadcast at send time.

A broadcast may be started long after it was built (scheduled, resumed, or a long run that crosses a quiet window), so an
app that owns the messaging rules (kill switch, quiet hours, caps, consent) is asked again when it actually sends:

* phase ``start`` / ``resume``: from ``runner._begin`` before the preview, with ``rows`` = every queued/deferred row;
* phase ``batch``: from the runner tick before each batch is sent, with ``rows`` = that batch's row names.

Handlers are registered as dotted paths under ``whatsapp_broadcast_send_guard`` and called as
``handler(broadcast=, gateway=, phase=, rows=)``. They return ``None`` (no opinion) or a dict:
``{"refuse": "<code>"}`` stops the whole start or batch (a start is refused, a running broadcast is paused with that
code), ``{"skip": {row: reason}}`` leaves those rows out for good (status ``skipped``), and
``{"defer": {row: datetime}}`` holds them until that time (status ``deferred``, ``next_attempt_at``). Fails closed: an
exception or a bad return refuses with ``send_guard_error``. A handler may write (audit rows); it runs in the runner's
transaction and must not commit.
"""

from __future__ import annotations

from typing import Any

import frappe

HOOK = "whatsapp_broadcast_send_guard"
RECIPIENT = "WhatsApp Broadcast Recipient"
ERROR = "send_guard_error"


def _paths() -> list[str]:
	raw = frappe.get_hooks(HOOK)
	if not raw:
		return []
	return [raw] if isinstance(raw, str) else list(raw)


def ask(broadcast: str, gateway: str, phase: str, rows: list[str]) -> tuple[str | None, dict, dict]:
	"""(refuse_code or None, skip {row: reason}, defer {row: datetime}) from every registered handler."""
	skip: dict[str, str] = {}
	defer: dict[str, Any] = {}
	try:
		paths = _paths()
	except Exception:
		frappe.log_error(title=f"{HOOK} lookup failed", message=frappe.get_traceback())
		return ERROR, {}, {}
	for path in paths:
		try:
			verdict = frappe.get_attr(path)(broadcast=broadcast, gateway=gateway, phase=phase, rows=list(rows))
		except Exception:
			frappe.log_error(title=f"{HOOK} failed", message=frappe.get_traceback())
			return ERROR, {}, {}
		if verdict is None:
			continue
		if not isinstance(verdict, dict):
			return ERROR, {}, {}
		if verdict.get("refuse"):
			return str(verdict["refuse"])[:140], {}, {}
		allowed = set(rows)
		skip.update({k: str(v or "send_guard")[:140] for k, v in (verdict.get("skip") or {}).items() if k in allowed})
		defer.update({k: v for k, v in (verdict.get("defer") or {}).items() if k in allowed and k not in skip})
	return None, skip, defer


def apply(broadcast: str, skip: dict, defer: dict) -> None:
	"""Write the handlers' skip / defer verdicts onto rows that are still queued or deferred."""
	for name, reason in skip.items():
		frappe.db.sql(
			f"update `tab{RECIPIENT}` set status='skipped', skip_reason=%s "
			"where name=%s and broadcast=%s and status in ('queued','deferred')",
			(reason, name, broadcast),
		)
	for name, when in defer.items():
		if name in skip:
			continue
		frappe.db.sql(
			f"update `tab{RECIPIENT}` set status='deferred', next_attempt_at=%s "
			"where name=%s and broadcast=%s and status in ('queued','deferred')",
			(when, name, broadcast),
		)


def _registered() -> bool:
	try:
		return bool(_paths())
	except Exception:
		return True  # ask() logs it and refuses


def pending_rows(broadcast: str) -> list[str]:
	return frappe.get_all(
		RECIPIENT, filters={"broadcast": broadcast, "status": ["in", ["queued", "deferred"]]}, pluck="name",
		order_by="creation asc", limit_page_length=0,
	)


def check_start(broadcast: str, gateway: str, *, resuming: bool) -> str | None:
	"""Ask the handlers before a start / resume. Returns the refusal code, else None (skips and defers are written)."""
	if not _registered():
		return None
	code, skip, defer = ask(broadcast, gateway, "resume" if resuming else "start", pending_rows(broadcast))
	if code:
		return code
	if skip or defer:
		apply(broadcast, skip, defer)
		frappe.get_doc("WhatsApp Broadcast", broadcast).recount()
	return None


def check_batch(broadcast: str, gateway: str, rows: list[str]) -> tuple[str | None, list[str]]:
	"""Ask the handlers before a batch. Returns (refusal code or None, the rows that may be sent now)."""
	if not rows or not _registered():
		return None, rows
	code, skip, defer = ask(broadcast, gateway, "batch", rows)
	if code:
		return code, []
	if skip or defer:
		apply(broadcast, skip, defer)
	return None, [r for r in rows if r not in skip and r not in defer]
