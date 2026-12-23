# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""WhatsApp Broadcast recipient intake: normalize, validate, filter and store recipient rows.

:func:`prepare` turns raw rows into ``WhatsApp Broadcast Recipient`` rows. Each row is ``queued`` or,
when policy refuses it, ``skipped`` with ``skip_reason``. Numbers that are not valid E.164 digits are
not stored; they are reported in ``invalid``. Opt-out checks reuse the outbound policy choke point
(:func:`outbound_policy.check_recipient`, which covers STOP and BSUID) and the marketing preference
from :func:`account_events.is_marketing_allowed`; nothing is reimplemented here.
"""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Any

import frappe
from frappe.utils import now as _now

from huf.ai.whatsapp.broadcast import params as broadcast_params, policy
from huf.ai.whatsapp.broadcast.support import fallback_config

RECIPIENT_DOCTYPE = "WhatsApp Broadcast Recipient"
PHONE_HEADERS = {"phone", "recipient", "phone_number", "phone number", "mobile", "wa_id", "whatsapp", "number"}


def normalize_recipient(raw: Any) -> str | None:
	"""Return the recipient as E.164 digits (no +), a BSUID verbatim, or None when invalid."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	if raw is None or not str(raw).strip():
		return None
	if bridge.is_bsuid(raw):
		return str(raw).strip()
	digits = bridge.normalize_phone(raw)
	if not digits.isdigit() or not (policy.get("min_phone_digits") <= len(digits) <= policy.get("max_phone_digits")):
		return None
	return digits


def _row_name(broadcast: str, recipient: str) -> str:
	# Mirrors WhatsApp Broadcast Recipient.autoname so duplicates are detected before insert.
	return f"{broadcast}-{recipient}"[:140]


def _is_us_plus_one(recipient: str) -> bool:
	return recipient.isdigit() and len(recipient) == 11 and recipient.startswith("1")


def _load_broadcast(broadcast: str):
	return frappe.get_doc("WhatsApp Broadcast", broadcast)


def _existing_names(broadcast: str) -> set[str]:
	return set(
		frappe.get_all(RECIPIENT_DOCTYPE, filters={"broadcast": broadcast}, pluck="name", limit_page_length=0)
	)


def _active_count(broadcast: str) -> int:
	return frappe.db.count(RECIPIENT_DOCTYPE, {"broadcast": broadcast, "status": ["!=", "skipped"]})


def _total_count(broadcast: str) -> int:
	return int(frappe.db.count(RECIPIENT_DOCTYPE, {"broadcast": broadcast}) or 0)


def _row_values(
	broadcast: str,
	recipient: str,
	status: str,
	skip_reason: str | None,
	params: dict | None,
	consent_source: str | None,
	consent_at: str | None,
	audience: str | None = None,
	fallback: dict | None = None,
) -> dict:
	"""One recipient row as stored column values (what ``Document.insert`` would write: defaults, name, opaque_ref,
	standard fields), built without a per-row INSERT so :func:`_bulk_insert` can write a whole batch at once."""
	doc = frappe.new_doc(RECIPIENT_DOCTYPE)
	doc.update(
		{
			"broadcast": broadcast,
			"recipient": recipient,
			"status": status,
			"skip_reason": skip_reason,
			"params": json.dumps(params) if params else None,
			"consent_source": consent_source,
			"consent_at": consent_at,
			"audience": audience,
			**(fallback or {}),
		}
	)
	doc.name = _row_name(broadcast, recipient)
	doc.opaque_ref = doc.name
	doc.docstatus = 0
	return doc.get_valid_dict(convert_dates_to_str=True)


# Column types whose value is stored in a VARCHAR: a value longer than the column is refused, never cut.
_VARCHAR_TYPES = {"Data", "Link", "Select", "Dynamic Link", "Read Only"}
_VARCHAR_DEFAULT = 140


def _field_rules() -> list[tuple[str, str, int | None, bool, str | None]]:
	"""``(fieldname, fieldtype, length, reqd, options)`` per stored field of the recipient doctype (from meta)."""
	from frappe.model import no_value_fields

	return [
		(df.fieldname, df.fieldtype, int(df.length or 0) or None, bool(df.reqd), df.options)
		for df in frappe.get_meta(RECIPIENT_DOCTYPE).fields
		if df.fieldtype not in no_value_fields
	]


def _row_problem(values: dict, rules: list, gateway_ok) -> str | None:
	"""Why ``values`` would fail ``Document.insert`` validation, or None (normalises ``consent_at`` in place).

	The bulk write skips ``Document.insert``, so the checks it ran are repeated here before any SQL: mandatory
	fields, VARCHAR length (refused, never truncated: ``consent_source`` is consent evidence), Select options,
	Datetime parsing, Email format and Link existence for the fallback gateways (``gateway_ok`` caches one lookup
	per distinct gateway per call). The row is reported as ``invalid`` with the returned reason, never stored."""
	from frappe.utils import get_datetime, validate_email_address

	for fieldname, fieldtype, length, reqd, options in rules:
		value = values.get(fieldname)
		empty = value is None or (isinstance(value, str) and not value.strip())
		if reqd and empty:
			return f"{fieldname} is required"
		if empty:
			continue
		if fieldtype in _VARCHAR_TYPES and len(str(value)) > (length or _VARCHAR_DEFAULT):
			return f"{fieldname} is longer than {length or _VARCHAR_DEFAULT} characters"
		if fieldtype == "Select" and options and str(value) not in options.split("\n"):
			return f"{fieldname} has an invalid value"
		if fieldtype in ("Datetime", "Date"):
			try:
				parsed = get_datetime(value)
			except Exception:
				parsed = None
			if parsed is None:
				return f"{fieldname} is not a valid date and time"
			values[fieldname] = parsed.strftime("%Y-%m-%d %H:%M:%S.%f") if fieldtype == "Datetime" else str(parsed.date())
		if fieldtype == "Data" and options == "Email" and not validate_email_address(str(value)):
			return f"{fieldname} is not a valid email address"
		if fieldtype == "Link" and options == "Gateway" and not gateway_ok(str(value)):
			return f"{fieldname} does not exist"
	return None


def _gateway_checker():
	"""A cached ``Gateway`` existence check: one lookup per distinct name per :func:`prepare` call."""
	known: dict[str, bool] = {}

	def ok(name: str) -> bool:
		if name not in known:
			known[name] = bool(frappe.db.exists("Gateway", name))
		return known[name]

	return ok


def _insert_sql(fields: list[str], count: int) -> str:
	"""Multi-row INSERT that tolerates ONLY a duplicate primary key (a row a concurrent call wrote first).

	Unlike ``INSERT IGNORE`` it does not turn other errors (data too long, bad date, NOT NULL) into warnings: those
	still raise. ``ON DUPLICATE KEY UPDATE name=name`` (MariaDB) / ``ON CONFLICT (name) DO NOTHING`` (Postgres)
	leaves the existing row untouched."""
	quote = '"' if frappe.conf.db_type == "postgres" else "`"
	cols = ", ".join(f"{quote}{f}{quote}" for f in fields)
	row = "(" + ", ".join(["%s"] * len(fields)) + ")"
	sql = f"INSERT INTO {quote}tab{RECIPIENT_DOCTYPE}{quote} ({cols}) VALUES " + ", ".join([row] * count)
	if frappe.conf.db_type == "postgres":
		return sql + ' ON CONFLICT ("name") DO NOTHING'
	return sql + " ON DUPLICATE KEY UPDATE `name` = `name`"


def _bulk_insert(broadcast: str, rows: list[dict]) -> set[str]:
	"""Write validated ``rows`` in multi-row INSERTs; return the names NOT written by this call.

	Rows were checked by :func:`_row_problem` first. Only a duplicate primary key is tolerated (see
	:func:`_insert_sql`): a row a concurrent call already wrote is left alone instead of raising
	DuplicateEntryError, so parallel adds to one Draft stay exactly-once. Every other DB error raises. Our rows are
	told apart by their ``creation`` stamp (one per call).

	Deliberately NOT fired per row: doc events (the ``"*"`` hooks in huf/hooks.py: run_hooked_agents,
	run_hooked_automations, run_doc_event_flows, event_alias.dispatch_doc_event, and other apps' ``"*"`` hooks)
	and the controller ``validate()``. Recipient rows are internal send-state written only by the broadcast API
	(the controller's ``in_broadcast_api`` guard holds by construction; ``opaque_ref`` is set in
	:func:`_row_values`); no shipped flow, automation or agent targets this doctype, and firing them per row was
	part of the ST-3 slowness. Huf has no batch-level doc event convention, so none is fired; listeners should
	watch ``WhatsApp Broadcast`` (its ``recount`` saves the counters) instead. Track changes is off, so no
	Version rows are lost."""
	rows = [r for r in rows if r]
	if not rows:
		return set()
	created = _now()
	stamp = {"owner": frappe.session.user, "modified_by": frappe.session.user, "creation": created, "modified": created}
	rows = [{**r, **stamp} for r in rows]
	fields = list(rows[0])
	chunk = max(1, min(int(policy.get("max_rows_per_request") or 1000), 1000))
	for i in range(0, len(rows), chunk):
		part = rows[i:i + chunk]
		frappe.db.sql(_insert_sql(fields, len(part)), tuple(r.get(f) for r in part for f in fields))
	names = [r["name"] for r in rows]
	ours: set[str] = set()
	for i in range(0, len(names), 1000):
		part = names[i:i + 1000]
		ours.update(frappe.get_all(RECIPIENT_DOCTYPE, filters={"broadcast": broadcast, "name": ["in", part], "creation": created},
			pluck="name", limit_page_length=0))
	return set(names) - ours


def _row_fallback(row: dict, broadcast_cfg: dict) -> tuple[dict, str | None]:
	"""Failover values for a recipient row: the row's own (validated) else the broadcast's, plus ``fallback_email``.

	The email comes from ``fallback_email`` or the audience member's ``params.fallback_email``."""
	own = {k: row[k] for k in fallback_config.CONFIG_FIELDS if row.get(k) not in (None, "")}
	try:
		cfg = {**broadcast_cfg, **fallback_config.clean(own)}
	except (ValueError, frappe.PermissionError) as exc:
		return {}, str(exc)
	params = row.get("params") if isinstance(row.get("params"), dict) else {}
	raw_email = row.get("fallback_email") or params.get("fallback_email")
	email = fallback_config.clean_email(raw_email)
	if raw_email and not email:
		return {}, "fallback_email is not a valid address."
	problem = fallback_config.check_complete(cfg.get("fallback_channels"), cfg.get("fallback_body"))
	return {**cfg, "fallback_email": email}, problem


def _audience_of(row: dict) -> str | None:
	"""The audience a row came from (set by ``set_broadcast_audiences``); None for manual rows."""
	return str(row.get("audience") or "").strip()[:140] or None


def _audience_kw(row: dict) -> dict:
	audience = _audience_of(row)
	return {"audience": audience} if audience else {}


def _policy_reason(gateway: str, recipient: str, is_marketing: bool) -> str | None:
	"""Skip reason from policy, or None when the recipient may be queued."""
	from huf.ai.whatsapp import account_events as events
	from huf.ai.whatsapp.outbound_policy import OutboundRefused, check_recipient

	try:
		check_recipient(gateway, recipient)  # STOP (opted_out) and BSUID (bsuid_recipient)
	except OutboundRefused as exc:
		return exc.code
	if is_marketing:
		if not events.is_marketing_allowed(gateway, recipient):
			return "marketing_opted_out"
		if _is_us_plus_one(recipient):
			return "us_plus_one_marketing"
	return None


def effective_cap(doc) -> int | None:
	"""Recipients a broadcast may hold: its own cap, else the default, bounded by the ceiling (None = no limit)."""
	cap = policy.get("max_recipients_default", doc)
	ceiling = policy.get("max_recipients_ceiling")
	if cap is None:
		return ceiling
	return cap if ceiling is None else min(int(cap), int(ceiling))


def prepare(broadcast: str, rows: list[dict]) -> dict:
	"""Validate and store recipient rows for ``broadcast``.

	``rows`` is ``[{"recipient": ..., "params": {...}?, "consent_source"?, "consent_at"?}]``.
	Returns ``{"added": n, "skipped": [{"recipient", "reason"}], "invalid": [{"recipient", "reason"}],
	"capped": bool, "capped_count": n, "cap": int | None}`` and recounts the broadcast counters. Does not commit; the caller owns the transaction.
	"""
	doc = _load_broadcast(broadcast)
	is_marketing = str(doc.category or "").upper() == "MARKETING"
	cap = effective_cap(doc)
	max_rows = policy.get("max_rows_per_broadcast")
	list_limit = policy.get("returned_list_limit")
	broadcast_fallback = fallback_config.snapshot(doc)
	seen = _existing_names(broadcast)
	active = _active_count(broadcast)
	total = _total_count(broadcast)

	added = 0
	capped_count = 0  # rows refused by the recipient cap (G-2): callers must not read a silent partial add as success
	skipped: list[dict[str, Any]] = []
	invalid: list[dict[str, Any]] = []
	pending: list[dict] = []  # rows to write, in order; written in bulk after the loop (ST-3 P1)
	policy_skips: dict[str, dict] = {}  # row name -> its skipped entry, to undo when a concurrent call wrote it first
	rules: list | None = None  # recipient field rules, loaded on the first row to check
	gateway_ok = _gateway_checker()

	def problem_of(values) -> str | None:
		nonlocal rules
		if not isinstance(values, dict):
			return None
		if rules is None:
			rules = _field_rules()
		return _row_problem(values, rules, gateway_ok)

	for row in rows or []:
		raw = row.get("recipient") if isinstance(row, dict) else None
		recipient = normalize_recipient(raw)
		if recipient is None:
			invalid.append({"recipient": raw, "reason": "invalid_number"})
			continue
		problem = broadcast_params.params_error(row.get("params"))
		if problem:
			invalid.append({"recipient": raw, "reason": f"invalid_params: {problem}"})
			continue

		fallback, problem = _row_fallback(row, broadcast_fallback)
		if problem:
			invalid.append({"recipient": raw, "reason": f"invalid_fallback: {problem}"})
			continue

		name = _row_name(broadcast, recipient)
		if name in seen:
			skipped.append({"recipient": recipient, "reason": "duplicate"})
			continue
		seen.add(name)

		if cap is not None and active >= cap:
			# Checked BEFORE policy-skipped rows are stored, so they cannot bypass the cap.
			# Not stored: a later run with a higher max_recipients can still add this contact.
			# Known limit (R7 U3): ``active`` is read once before the loop, so two concurrent adds to one Draft can each
			# fill up to the cap and together exceed it (as before the bulk write); recount() stays exact. Rows are
			# still exactly-once by primary key. A name cut at 140 characters can make two long BSUIDs collide; the
			# second is reported as ``duplicate``.
			skipped.append({"recipient": recipient, "reason": "max_recipients"})
			capped_count += 1
			continue
		if total >= max_rows:
			skipped.append({"recipient": recipient, "reason": "row_ceiling"})
			continue

		reason = _policy_reason(doc.gateway, recipient, is_marketing)
		if reason is not None:
			values = _row_values(broadcast, recipient, "skipped", reason, None, None, None, **_audience_kw(row))
			problem = problem_of(values)
			if problem:
				seen.discard(name)
				invalid.append({"recipient": raw, "reason": f"invalid_field: {problem}"})
				continue
			pending.append(values)
			total += 1
			entry = {"recipient": recipient, "reason": reason}
			skipped.append(entry)
			policy_skips[name] = entry
			continue

		params = row.get("params") if isinstance(row.get("params"), dict) else None
		values = _row_values(
			broadcast,
			recipient,
			"queued",
			None,
			params,
			row.get("consent_source") or None,
			row.get("consent_at") or None,
			fallback=fallback,
			**_audience_kw(row),
		)
		problem = problem_of(values)
		if problem:
			seen.discard(name)
			invalid.append({"recipient": raw, "reason": f"invalid_field: {problem}"})
			continue
		pending.append(values)
		active += 1
		total += 1
		added += 1

	lost = _bulk_insert(broadcast, pending)
	for r in pending:
		if not r or r["name"] not in lost:
			continue
		entry = policy_skips.get(r["name"])
		if entry is not None:
			skipped.remove(entry)
		else:
			added -= 1
		skipped.append({"recipient": r["recipient"], "reason": "duplicate"})

	doc.recount()
	return {
		"added": added,
		"skipped": skipped[:list_limit],
		"skipped_total": len(skipped),
		"invalid": invalid[:list_limit],
		"invalid_total": len(invalid),
		"capped": capped_count > 0,
		"capped_count": capped_count,
		"cap": cap,
	}


def parse_csv(text: str) -> list[dict]:
	"""Parse CSV text into prepare() rows.

	The recipient column is the first header matching a known phone header (``phone``, ``recipient``,
	``phone_number``, ``mobile``, ``wa_id``, ``whatsapp``, ``number``; case, spaces and dashes ignored).
	A leading UTF-8 BOM is stripped. Named columns set per-recipient header and button values:
	``header`` (text, or an https link for a media header), ``header_lat`` / ``header_lng`` /
	``header_name`` / ``header_address`` (location header), ``button_url_<n>`` (link suffix) and
	``button_code_<n>`` (copy code) where ``n`` is the button index from 0. Every other column becomes
	``params["body"]`` in column order. An empty cell uses the broadcast default. Blank lines are skipped.
	Raises ValueError when no phone header is present.
	"""
	text = (text or "").lstrip("\ufeff")
	reader = csv.reader(io.StringIO(text))
	header = None
	for cells in reader:
		if any(c.strip() for c in cells):
			header = cells
			break
	if header is None:
		return []

	keys = [h.strip().lower().replace("-", "_") for h in header]
	phone_idx = next((i for i, k in enumerate(keys) if k in PHONE_HEADERS), None)
	if phone_idx is None:
		raise ValueError("CSV needs a 'phone' or 'recipient' column")
	named = {i: k for i, k in enumerate(keys) if k in _HEADER_COLUMNS or _BUTTON_COLUMN.match(k)}
	body_idx = [i for i in range(len(header)) if i != phone_idx and i not in named]

	out: list[dict] = []
	for cells in reader:
		if not any(c.strip() for c in cells):
			continue
		padded = cells + [""] * (len(header) - len(cells))
		params: dict[str, Any] = {"body": [padded[i] for i in body_idx]}
		_apply_named_columns(params, {k: padded[i].strip() for i, k in named.items() if padded[i].strip()})
		out.append({"recipient": padded[phone_idx].strip(), "params": params})
	return out


_HEADER_COLUMNS = {"header", "header_lat", "header_lng", "header_name", "header_address"}
_BUTTON_COLUMN = re.compile(r"^button_(url|code)_(\d)$")


def _apply_named_columns(params: dict[str, Any], values: dict[str, str]) -> None:
	if any(k in values for k in ("header_lat", "header_lng")):
		params["header"] = [{
			"type": "location", "latitude": values.get("header_lat"), "longitude": values.get("header_lng"),
			**{k: values[f"header_{k}"] for k in ("name", "address") if f"header_{k}" in values},
		}]
	elif "header" in values:
		params["header"] = [values["header"]]
	buttons = []
	for key, value in sorted(values.items()):
		m = _BUTTON_COLUMN.match(key)
		if m:
			kind, index = m.groups()
			buttons.append({"index": int(index), "sub_type": "url", "text": value} if kind == "url"
				else {"index": int(index), "sub_type": "copy_code", "code": value})
	if buttons:
		params["button"] = sorted(buttons, key=lambda b: b["index"])
