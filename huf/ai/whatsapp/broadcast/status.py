# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""WhatsApp Broadcast: apply Meta delivery statuses and user stops to Broadcast Recipient rows.

Rows only ever move forward in rank (queued/deferred 0 < sending 1 < unknown 1.5 < sent 2 < failed < delivered 3
< read 4). ``failed`` never overwrites delivered/read, and a replayed (wamid, status) is a no-op because it
cannot raise the rank, so Meta's retries and out-of-order deliveries are safe. Callers wrap these in
try/except; a failure here must never break webhook ingest.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import frappe

from huf.ai.gateway_adapters import whatsapp_errors as _errors

RECIPIENT = "WhatsApp Broadcast Recipient"
BROADCAST = "WhatsApp Broadcast"
_COUNTED = frozenset(("queued", "sending", "sent", "delivered", "read", "failed", "deferred", "unknown", "skipped"))
PAUSE_ON_FAILURE_CODES = _errors._PAUSE_CODES  # one table: 132015/132016/135000/131042
MARKETING_STOP_CODE = 131050
PER_USER_LIMIT_CODE = 131049
PER_USER_LIMIT_REASON = "per_user_marketing_limit"
# A stopped contact must not be messaged by a broadcast that has not finished.
_LIVE_BROADCAST = ("Scheduled", "Queued", "Running", "Paused")

# status -> (rank, column holding its timestamp)
_RANK = {"queued": 0, "deferred": 0, "sending": 1, "unknown": 1.5, "sent": 2, "failed": 2.5, "delivered": 3, "read": 4}
_META = {"sent": ("sent", "sent_at"), "delivered": ("delivered", "delivered_at"), "read": ("read", "read_at"), "played": ("read", "read_at"), "failed": ("failed", "failed_at")}


def _when(timestamp: Any) -> datetime:
	"""Meta's epoch as a naive datetime in the SITE timezone, like ``now_datetime()`` (the sender's ``sent_at``)."""
	try:
		ts = int(float(timestamp))
		if ts > 0:
			tz = ZoneInfo(frappe.utils.get_system_timezone())
			return datetime.fromtimestamp(ts, tz=tz).replace(tzinfo=None)
	except (TypeError, ValueError, OverflowError, OSError):
		pass
	return frappe.utils.now_datetime()


def _first_error(errors: Any) -> tuple[int | None, str]:
	first = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
	try:
		code = int(first.get("code"))
	except (TypeError, ValueError):
		code = None
	parts = [str(first.get("title") or first.get("message") or "").strip()]
	details = (first.get("error_data") or {}).get("details") if isinstance(first.get("error_data"), dict) else ""
	if details:
		parts.append(str(details).strip())
	return code, " - ".join(p for p in parts if p)[:500]


def _gateway_ok(row: dict, gateway: str | None) -> bool:
	"""A status may only touch rows whose Broadcast belongs to the webhook's gateway."""
	if gateway is None:
		return True
	return bool(gateway) and frappe.db.get_value(BROADCAST, row["broadcast"], "gateway") == gateway


def _find_row(wamid: str | None, opaque_ref: str | None, gateway: str | None = None) -> dict | None:
	fields = ["name", "broadcast", "status", "wamid", "recipient"]
	if wamid:
		rows = frappe.get_all(RECIPIENT, filters={"wamid": wamid}, fields=fields, limit_page_length=1)
		if rows and _gateway_ok(rows[0], gateway):
			return rows[0]
	if opaque_ref and len(str(opaque_ref)) <= 256:
		rows = frappe.get_all(RECIPIENT, filters={"name": str(opaque_ref)}, fields=fields, limit_page_length=1)
		if rows and _gateway_ok(rows[0], gateway):
			return rows[0]
	return None


def _recount(broadcast: str) -> None:
	"""O(N) reconciliation from recipient rows. Not for the webhook hot path (see ``_bump``)."""
	frappe.get_doc(BROADCAST, broadcast).recount()


def _row_count() -> int:
	return int(frappe.db.sql("select row_count()")[0][0])


def _bump(broadcast: str, old: str, new: str) -> None:
	"""Atomic counter move old -> new on the Broadcast row, in the caller's transaction."""
	if old == new or old not in _COUNTED or new not in _COUNTED:
		return
	frappe.db.sql(
		f"update `tab{BROADCAST}` set `{old}`=greatest(`{old}`, 1) - 1, `{new}`=`{new}` + 1 where name=%s",
		broadcast,
	)


def _try_update(name: str, current: str, values: dict[str, Any]) -> bool:
	set_sql = ", ".join(f"`{k}`=%({k})s" for k in values)
	frappe.db.sql(
		f"update `tab{RECIPIENT}` set {set_sql} where name=%(_name)s and status=%(_current)s",
		{**values, "_name": name, "_current": current},
	)
	return _row_count() == 1


def apply_status(
	wamid: str | None,
	status: str,
	timestamp: int | str | None = None,
	errors: list | None = None,
	opaque_ref: str | None = None,
	gateway: str | None = None,
) -> bool:
	"""Apply one Meta status to its recipient row (wamid first, then opaque_ref). True if a row changed.

	``gateway`` scopes matching to that gateway's broadcasts (None disables the check; tests only).
	Broadcast counters are moved by atomic deltas in the same transaction as the row update;
	``WhatsAppBroadcast.recount()`` stays the reconciliation path (resume_stale / completion).
	"""
	meta = _META.get(str(status or "").lower())
	if not meta or not (wamid or opaque_ref):
		return False
	new, time_col = meta
	row = _find_row(str(wamid) if wamid else None, opaque_ref, gateway)
	if not row:
		return False
	current = row["status"]
	if current == "skipped" or _RANK.get(new, 0) <= _RANK.get(current, 0):
		return False  # never backwards, never overwrite delivered/read with failed, replays are no-ops

	values: dict[str, Any] = {"status": new, time_col: _when(timestamp)}
	code = None
	limited = False
	if new == "failed":
		code, message = _first_error(errors)
		values.update({"error_code": int(code or 0), "error_message": message})  # Int column is NOT NULL
		if code == PER_USER_LIMIT_CODE:
			# terminal, never resent: the message was not delivered (failed never overwrites delivered/read)
			limited = True
			new = "skipped"
			values.pop("failed_at", None)
			values.update({"status": "skipped", "skip_reason": PER_USER_LIMIT_REASON})
	if not row.get("wamid") and wamid:
		values["wamid"] = wamid
	# Conditional UPDATE: a concurrent webhook that already advanced the row wins.
	if not _try_update(row["name"], current, values):
		# Under REPEATABLE READ our snapshot may be stale: decide from the current, locked row.
		cur = frappe.db.get_value(RECIPIENT, row["name"], "status", for_update=True)
		if cur is None or cur == "skipped" or _RANK.get(new, 0) <= _RANK.get(cur, 0):
			return False
		if not _try_update(row["name"], cur, values):
			return False
		current = cur
	_bump(row["broadcast"], current, new)
	if code == MARKETING_STOP_CODE and (new == "failed" or limited):
		_record_marketing_stop(row)
	if new == "failed" and code in PAUSE_ON_FAILURE_CODES:
		_pause(row["broadcast"], f"WhatsApp error {code} (messages dropped by pacing)" if code == 135000 else f"WhatsApp error {code}")
	from huf.ai.whatsapp.broadcast import progress
	from huf.ai.whatsapp.broadcast.support import failover

	if new == "failed":
		failover.maybe_failover(row["name"], code)
	elif new in ("delivered", "read"):
		failover.note_wa_delivered(row["name"], new)
	progress.publish(row["broadcast"])
	return True


def _record_marketing_stop(row: dict) -> None:
	"""131050 (user stopped marketing): same consent record the send path writes; it also skips the contact's other
	pending rows in live broadcasts via ``apply_user_stop``. Never raises."""
	try:
		from huf.ai.whatsapp import account_events

		gateway = frappe.db.get_value(BROADCAST, row["broadcast"], "gateway")
		if gateway and row.get("recipient"):
			account_events.record_user_preferences(
				gateway, [{"category": account_events.MARKETING, "value": "stop", "wa_id": row["recipient"], "detail": "131050"}]
			)
	except Exception:
		frappe.log_error(title="WhatsApp broadcast marketing-stop consent failed", message=frappe.get_traceback())


def _pause(broadcast: str, reason: str) -> None:
	try:
		from huf.ai.whatsapp.broadcast import runner as broadcast_runner  # written by another work package

		broadcast_runner.pause(broadcast, reason)
	except Exception:
		frappe.log_error(title="WhatsApp broadcast pause failed", message=f"{broadcast}: {reason}\n{frappe.get_traceback()}")


def apply_user_stop(gateway: str, recipient: str) -> int:
	"""Skip this contact's queued/deferred rows in unfinished broadcasts of the gateway. Returns rows skipped."""
	from huf.ai.whatsapp.account_events import _norm_sender

	key = _norm_sender(recipient)
	if not gateway or not key:
		return 0
	rows = frappe.db.sql(
		f"""select r.name, r.broadcast from `tab{RECIPIENT}` r
		join `tabWhatsApp Broadcast` b on b.name = r.broadcast
		where b.gateway=%s and b.status in %s and r.recipient=%s and r.status in ('queued','deferred')""",
		(gateway, _LIVE_BROADCAST, key),
	)
	skipped = 0
	touched = set()
	for name, broadcast in rows:
		frappe.db.sql(
			f"update `tab{RECIPIENT}` set status='skipped', skip_reason='opted_out' where name=%s and status in ('queued','deferred')",
			name,
		)
		if frappe.db.sql(f"select 1 from `tab{RECIPIENT}` where name=%s and status='skipped' and skip_reason='opted_out'", name):
			skipped += 1
			touched.add(broadcast)
	for broadcast in touched:
		_recount(broadcast)
	return skipped


# --------------------------------------------------------------------------- hooks called from shared modules
# Each never raises: a broadcast problem must not break webhook ingest or the STOP reply.


def apply_from_webhook(status: dict, gateway: str | None = None) -> bool:
	"""Mirror one Meta ``statuses[]`` entry onto its recipient row; park it when the row has no wamid yet.

	True when the broadcast side owns the wamid (applied, replayed, parked, or errored), so the caller must not
	treat it as an untracked tool/template send."""
	try:
		applied = apply_status(
			status.get("id"),
			str(status.get("status") or "").lower(),
			status.get("timestamp"),
			status.get("errors") if isinstance(status.get("errors"), list) else None,
			status.get("biz_opaque_callback_data"),
			gateway=gateway or "",
		)
		if applied or _park_if_unmatched(status, gateway):
			return True
		return _find_row(str(status.get("id") or ""), status.get("biz_opaque_callback_data"), gateway or "") is not None
	except Exception:
		frappe.log_error(title="WhatsApp broadcast status failed", message=frappe.get_traceback())
		return True


# --------------------------------------------------------------------------- parked statuses (status-before-commit race)
# Meta can deliver sent/delivered/read 1-4s after the POST, before the sender committed the row's wamid. Such a
# status is parked here and re-applied once the wamid is committed (send path) or by the */5 sweep; 24h expiry.

PENDING = "WhatsApp Status Pending"
PENDING_TTL_HOURS = 24
_ACTIVE_WINDOW_MINUTES = 60


def _broadcast_active(gateway: str) -> bool:
	"""Only gateways with a live or just-finished broadcast can have a racing status (keeps chat statuses out)."""
	return bool(
		frappe.db.sql(
			f"select 1 from `tab{BROADCAST}` where gateway=%s and (status in %s or modified >= %s) limit 1",
			(gateway, _LIVE_BROADCAST, frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-_ACTIVE_WINDOW_MINUTES)),
		)
	)


def _park_if_unmatched(status: dict, gateway: str | None) -> bool:
	wamid = status.get("id")
	state = str(status.get("status") or "").lower()
	if not wamid or not gateway or state not in _META:
		return False
	# a row exists (any gateway): the status was a replay/downgrade or another gateway's: never park
	if _find_row(str(wamid), None, None) is not None:
		return False
	opaque = status.get("biz_opaque_callback_data")
	if opaque and len(str(opaque)) <= 256 and frappe.db.exists(RECIPIENT, str(opaque)):
		return False
	if not _broadcast_active(gateway):
		return False
	if frappe.db.exists(PENDING, {"wamid": str(wamid), "status": state, "gateway": gateway}):
		return False
	errors = status.get("errors") if isinstance(status.get("errors"), list) else None
	frappe.get_doc(
		{
			"doctype": PENDING,
			"wamid": str(wamid)[:255],
			"status": state,
			"timestamp": str(status.get("timestamp") or "")[:32],
			"gateway": gateway,
			"opaque_ref": str(opaque)[:255] if opaque else None,
			"errors": json.dumps(errors)[:20000] if errors else None,
			"received_at": frappe.utils.now_datetime(),
			"attempts": 0,
		}
	).insert(ignore_permissions=True, ignore_links=True)
	return True


def apply_pending(wamid: str | None = None) -> int:
	"""Re-apply parked statuses (for one wamid, or all) and drop those whose row now exists or that expired.

	Returns the number of statuses applied. Never raises. Does not commit: the caller owns the transaction."""
	applied = 0
	try:
		filters: dict[str, Any] = {"wamid": wamid} if wamid else {}
		rows = frappe.get_all(
			PENDING,
			filters=filters,
			fields=["name", "wamid", "status", "timestamp", "gateway", "opaque_ref", "errors", "received_at", "attempts"],
			order_by="received_at asc",
			limit_page_length=500,
		)
		cutoff = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-PENDING_TTL_HOURS)
		for p in rows:
			try:
				errors = json.loads(p["errors"]) if p.get("errors") else None
				if apply_status(p["wamid"], p["status"], p["timestamp"], errors, p.get("opaque_ref"), gateway=p.get("gateway") or ""):
					applied += 1
				if _find_row(p["wamid"], p.get("opaque_ref"), p.get("gateway") or "") is not None or (
					p.get("received_at") and p["received_at"] < cutoff
				):
					frappe.db.delete(PENDING, {"name": p["name"]})
				elif not wamid:
					frappe.db.set_value(PENDING, p["name"], "attempts", int(p.get("attempts") or 0) + 1, update_modified=False)
			except Exception:
				frappe.log_error(title="WhatsApp parked status apply failed", message=frappe.get_traceback())
	except Exception:
		frappe.log_error(title="WhatsApp parked status sweep failed", message=frappe.get_traceback())
	return applied


def sweep_pending() -> None:
	"""*/5 cron: re-apply every parked status and expire the old ones."""
	apply_pending()
	frappe.db.commit()


def on_stop_keyword(gateway: str, sender_id: str) -> None:
	"""A STOP keyword skips the contact's queued/deferred rows."""
	try:
		apply_user_stop(gateway, sender_id)
	except Exception:
		frappe.log_error(title="WhatsApp broadcast STOP-keyword skip failed", message=frappe.get_traceback())


_PAUSE_TEMPLATE_STATUSES = ("PAUSED", "DISABLED", "REJECTED")


def template_pause_reason(update: dict[str, Any]) -> str:
	"""Reason to pause broadcasts for this template webhook, or "" when it is harmless."""
	if "new_quality_score" in update or update.get("kind") == "quality":
		return "quality_red" if str(update.get("new_quality_score") or "").upper() == "RED" else ""
	if "new_category" in update or update.get("kind") == "category":
		return "category_marketing" if str(update.get("new_category") or "").upper() == "MARKETING" else ""
	status = str(update.get("event") or update.get("status") or "").upper()
	return status.lower() if status in _PAUSE_TEMPLATE_STATUSES else ""


def pause_on_template_update(update: dict[str, Any], account: str | None = None) -> None:
	"""Pause Running broadcasts of a template that was paused/disabled/rejected, turned RED or became MARKETING."""
	try:
		reason = template_pause_reason(update)
		name = str(update.get("message_template_name") or update.get("name") or "").strip()
		if reason and name:
			from huf.ai.whatsapp.broadcast import runner

			runner.pause_for_template(account or "", name, reason)
	except Exception:
		frappe.logger("huf").warning("WhatsApp broadcast template pause failed", exc_info=True)
