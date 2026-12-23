# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``whatsapp_broadcast_send_guard``: an external app's say over a broadcast at send time.

A broadcast may be started long after it was built (scheduled, resumed, or a long run that crosses a quiet window), so an
app that owns the messaging rules (kill switch, quiet hours, caps, consent) is asked again when it actually sends:

* phase ``start`` / ``resume``: from ``runner._begin`` before the preview, with ``rows`` = ``[]``. This answer is about the
  broadcast as a whole (kill switch, sends off, caps, ownership): it runs inside the web request, so per-recipient work
  belongs in the batch phase, which sees every row before it is sent;
* phase ``batch``: from the runner tick before each batch is sent, with ``rows`` = that batch's row names.

Handlers are registered as dotted paths under ``whatsapp_broadcast_send_guard`` and called as
``handler(broadcast=, gateway=, phase=, rows=)``. They return ``None`` (no opinion) or a dict:
``{"refuse": "<code>"}`` stops the whole start or batch (a start is refused, a running broadcast is paused with that
code), ``{"skip": {row: reason}}`` leaves those rows out for good (status ``skipped``), and
``{"defer": {row: datetime}}`` holds them until that time (status ``deferred``, ``next_attempt_at``). Fails closed: an
exception or a bad return refuses with ``send_guard_error``, and the writes that handler made are rolled back. A handler
may write (audit rows); it runs in the runner's transaction and must not commit.

An app that owns a broadcast's rules marks it: ``send_guard_app`` on the WhatsApp Broadcast or on its Gateway names the
app. Such a broadcast fails closed with ``send_guard_missing`` when that app is not installed or registers no handler
(an uninstalled app, a hooks miss), instead of sending with nobody checking it. Broadcasts with no mark need no handler.
"""

from __future__ import annotations

from typing import Any

import frappe

HOOK = "whatsapp_broadcast_send_guard"
RECIPIENT = "WhatsApp Broadcast Recipient"
ERROR = "send_guard_error"
MISSING = "send_guard_missing"
_SAVEPOINT = "wa_broadcast_send_guard"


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
		_savepoint()
		try:
			verdict = frappe.get_attr(path)(broadcast=broadcast, gateway=gateway, phase=phase, rows=list(rows))
		except Exception:
			_rollback_savepoint()  # a handler that raised half way leaves none of its writes behind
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


def _chunks(names: list[str], size: int = 500):
	for i in range(0, len(names), size):
		yield tuple(names[i : i + size])


def apply(broadcast: str, skip: dict, defer: dict) -> None:
	"""Write the handlers' skip / defer verdicts onto rows that are still queued or deferred.

	Grouped: one update per distinct skip reason / defer time (and per 500 rows), not one per row."""
	by_reason: dict[str, list[str]] = {}
	for name, reason in skip.items():
		by_reason.setdefault(reason, []).append(name)
	for reason, names in by_reason.items():
		for chunk in _chunks(names):
			frappe.db.sql(
				f"update `tab{RECIPIENT}` set status='skipped', skip_reason=%s "
				"where name in %s and broadcast=%s and status in ('queued','deferred')",
				(reason, chunk, broadcast),
			)
	by_time: dict[Any, list[str]] = {}
	for name, when in defer.items():
		if name not in skip:
			by_time.setdefault(when, []).append(name)
	for when, names in by_time.items():
		for chunk in _chunks(names):
			frappe.db.sql(
				f"update `tab{RECIPIENT}` set status='deferred', next_attempt_at=%s "
				"where name in %s and broadcast=%s and status in ('queued','deferred')",
				(when, chunk, broadcast),
			)


def _savepoint() -> None:
	try:
		frappe.db.savepoint(_SAVEPOINT)
	except Exception:
		pass  # no database (unit tests); the refusal still stands


def _rollback_savepoint() -> None:
	try:
		frappe.db.rollback(save_point=_SAVEPOINT)
	except Exception:
		pass


def _registered() -> bool:
	try:
		return bool(_paths())
	except Exception:
		return True  # ask() logs it and refuses


def required_app(broadcast: str, gateway: str) -> str | None:
	"""The app that must approve this broadcast (``send_guard_app`` on the broadcast, else on its gateway), or None."""
	app = frappe.db.get_value("WhatsApp Broadcast", broadcast, "send_guard_app")
	if not app and gateway:
		app = frappe.db.get_value("Gateway", gateway, "send_guard_app")
	return (app or "").strip() or None


def missing_guard(broadcast: str, gateway: str) -> str | None:
	"""``send_guard_missing`` when the broadcast names an app whose handler is not there (the app is not installed or
	registers none). Unreadable state also refuses. None when no app is named or its handler is registered."""
	try:
		app = required_app(broadcast, gateway)
		if not app:
			return None
		if app not in frappe.get_installed_apps():
			return MISSING
		if not any(str(p).split(".", 1)[0] == app for p in _paths()):
			return MISSING
	except Exception:
		frappe.log_error(title=f"{HOOK} owner check failed", message=frappe.get_traceback())
		return MISSING
	return None


def check_start(broadcast: str, gateway: str, *, resuming: bool) -> str | None:
	"""Ask the handlers before a start / resume. Returns the refusal code, else None. Broadcast-level only: no rows are
	sent to the handlers here (every row is checked in its batch), so a large audience costs nothing in the request."""
	missing = missing_guard(broadcast, gateway)
	if missing:
		return missing
	if not _registered():
		return None
	code, skip, defer = ask(broadcast, gateway, "resume" if resuming else "start", [])
	return code or None


def check_batch(broadcast: str, gateway: str, rows: list[str]) -> tuple[str | None, list[str]]:
	"""Ask the handlers before a batch. Returns (refusal code or None, the rows that may be sent now)."""
	if not rows:
		return None, rows
	missing = missing_guard(broadcast, gateway)
	if missing:
		return missing, []
	if not _registered():
		return None, rows
	code, skip, defer = ask(broadcast, gateway, "batch", rows)
	if code:
		return code, []
	if skip or defer:
		apply(broadcast, skip, defer)
	return None, [r for r in rows if r not in skip and r not in defer]
