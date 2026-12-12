# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Daily pull of billed cost from provider admin APIs into AI Billed Cost.

Behind Agent Settings ``enable_billing_reconciliation`` (default off): with the flag off no
account is read and no request is made. Each account is isolated, rows are upserted by a
deterministic name (so re-syncs are idempotent), and a failed fetch leaves existing rows alone.
Agent Run rows are never touched.
"""

import hashlib
import re
from datetime import date, datetime, timedelta, timezone

import frappe

try:
	from frappe.exceptions import DuplicateEntryError
except Exception:  # frappe-less test environments

	class DuplicateEntryError(Exception):
		pass


ACCOUNT = "AI Billing Account"
BILLED = "AI Billed Cost"
_VALUE_FIELDS = ("ai_model", "amount", "currency", "input_tokens", "output_tokens", "cached_tokens", "requests")
_DATE_SUFFIX = re.compile(r"[-@](\d{8}|\d{4}-\d{2}-\d{2})$")
_LOCK_KEY = "huf:billing:sync:{account}"
_LOCK_TTL = 900  # seconds; frees itself if a worker dies mid-sync


def is_enabled() -> bool:
	try:
		return bool(int(frappe.db.get_single_value("Agent Settings", "enable_billing_reconciliation") or 0))
	except Exception:
		return False


def billed_row_name(account: str, day: str, model: str | None, scope: str | None, line_item: str | None) -> str:
	raw = "|".join((account or "", str(day), model or "", scope or "", line_item or ""))
	return "bc-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def aggregate_rows(rows: list[dict]) -> dict[tuple, dict]:
	"""Merge rows that share (date, model, scope, line_item) by summing amount and tokens."""
	merged: dict[tuple, dict] = {}
	for row in rows:
		key = (row["date"], row.get("model") or "", row.get("scope") or "", row.get("line_item") or "")
		current = merged.get(key)
		if current is None:
			merged[key] = dict(row)
			continue
		for field in ("amount", "input_tokens", "output_tokens", "cached_tokens", "requests"):
			current[field] = (current.get(field) or 0) + (row.get(field) or 0)
	return merged


def map_models(provider: str, labels: set[str]) -> dict[str, str]:
	"""Provider label -> AI Model name for labels that match a model of that provider."""
	if not labels:
		return {}
	models = frappe.get_all("AI Model", filters={"provider": provider}, fields=["name", "model_name"], limit_page_length=0)
	by_key: dict[str, str] = {}
	for m in models:
		for key in (m.get("name"), m.get("model_name")):
			if key:
				by_key.setdefault(key, m["name"])
	out = {}
	for label in labels:
		for candidate in (label, _DATE_SUFFIX.sub("", label)):
			if candidate in by_key:
				out[label] = by_key[candidate]
				break
	return out


def upsert_rows(
	account: str,
	provider: str,
	rows: list[dict],
	now: str,
	existing: dict[str, dict] | None = None,
	seen: set | None = None,
) -> dict:
	"""Insert new rows and update changed ones. Returns counts; row names go into ``seen``."""
	merged = aggregate_rows(rows)
	mapping = map_models(provider, {m[1] for m in merged if m[1]})
	if existing is None:
		days = sorted({k[0] for k in merged})
		existing = {}
		if days:
			for r in frappe.get_all(
				BILLED,
				filters={"billing_account": account, "date": ["between", [days[0], days[-1]]]},
				fields=["name", *_VALUE_FIELDS],
				limit_page_length=0,
			):
				existing[r["name"]] = r
	counts = {"inserted": 0, "updated": 0, "unchanged": 0}
	for (day, model, scope, line_item), row in merged.items():
		name = billed_row_name(account, day, model, scope, line_item)
		values = {
			"ai_model": mapping.get(model),
			"amount": round(float(row["amount"]), 6),
			"currency": row.get("currency") or "USD",
			"input_tokens": int(row.get("input_tokens") or 0),
			"output_tokens": int(row.get("output_tokens") or 0),
			"cached_tokens": int(row.get("cached_tokens") or 0),
			"requests": int(row.get("requests") or 0),
		}
		if seen is not None:
			seen.add(name)
		current = existing.get(name)
		if current is None:
			doc = frappe.new_doc(BILLED)
			doc.update(
				{
					"name": name,
					"billing_account": account,
					"date": day,
					"model": model or None,
					"scope": scope or None,
					"line_item": line_item or None,
					"fetched_at": now,
					**values,
				}
			)
			try:
				doc.insert(ignore_permissions=True)
				counts["inserted"] += 1
			except DuplicateEntryError:
				# Another sync wrote this row between our read and insert: update it instead.
				frappe.db.set_value(BILLED, name, {**values, "fetched_at": now}, update_modified=False)
				counts["updated"] += 1
		elif any(_differs(current.get(k), v) for k, v in values.items()):
			frappe.db.set_value(BILLED, name, {**values, "fetched_at": now}, update_modified=False)
			counts["updated"] += 1
		else:
			counts["unchanged"] += 1
	return counts


def _differs(a, b) -> bool:
	if isinstance(b, float) or isinstance(a, float):
		try:
			return abs(float(a or 0) - float(b or 0)) > 1e-9
		except (TypeError, ValueError):
			return True
	return (a or None) != (b or None)


def _client_for(account):
	"""Build the client for an account doc. The key is read here and nowhere else."""
	from huf.ai.billing.clients import get_client

	key = account.get_password("admin_api_key", raise_exception=False)
	options = {"scope": account.org_scope}
	if account.billing_api == "Anthropic Cost Report":
		options["anthropic_version"] = account.get("anthropic_version") or frappe.conf.get("huf_anthropic_version")
		options["auth_style"] = frappe.conf.get("huf_anthropic_auth_style")
	return get_client(account.billing_api, key, **options)


def window(lookback_days: int, today: date | None = None) -> tuple[date, date]:
	today = today or datetime.now(timezone.utc).date()
	return today - timedelta(days=max(int(lookback_days or 1), 1)), today + timedelta(days=1)


def prune_stale(account: str, start: date, end: date, keep: set) -> int:
	"""Delete rows of ``account`` dated in ``[start, end)`` that the latest fetch did not return."""
	last = (end - timedelta(days=1)).isoformat()
	names = [
		r["name"]
		for r in frappe.get_all(
			BILLED,
			filters={"billing_account": account, "date": ["between", [start.isoformat(), last]]},
			fields=["name"],
			limit_page_length=0,
		)
		if r["name"] not in keep
	]
	if names:
		frappe.db.delete(BILLED, {"name": ["in", names]})
	return len(names)


def _acquire(account_name: str):
	"""A cross-process lock per account; None when another sync holds it."""
	cache = frappe.cache()
	lock = cache.lock(cache.make_key(_LOCK_KEY.format(account=account_name)), timeout=_LOCK_TTL)
	return lock if lock.acquire(blocking=False) else None


def _release(lock) -> None:
	try:
		lock.release()
	except Exception:
		pass  # expired or already released


def sync_account(account_name: str, client=None) -> dict:
	"""Sync one account (one at a time per account). Never raises; the outcome is recorded."""
	try:
		lock = _acquire(account_name)
	except Exception:
		lock = False  # no lock backend: run unlocked rather than skip the sync
	if lock is None:
		return {"account": account_name, "ok": False, "error": "A sync for this account is already running."}
	try:
		return _sync_account(account_name, client)
	finally:
		if lock:
			_release(lock)


def _sync_account(account_name: str, client=None) -> dict:
	now = frappe.utils.now()
	try:
		account = frappe.get_doc(ACCOUNT, account_name)
		client = client or _client_for(account)
		start, end = window(account.lookback_days)
		fetched = client.fetch(start, end)  # fully read before any write
		seen: set = set()
		counts = upsert_rows(account.name, account.provider, fetched.rows, now, seen=seen)
		counts["deleted"] = prune_stale(account.name, start, end, seen)
		note = f"{fetched.skipped} skipped" if fetched.skipped else ""
		frappe.db.set_value(
			ACCOUNT,
			account.name,
			{"last_synced_at": now, "last_sync_status": "OK", "last_sync_error": note},
			update_modified=False,
		)
		return {"account": account.name, "ok": True, "skipped": fetched.skipped, **counts}
	except Exception as exc:
		message = str(exc)[:300]
		try:
			frappe.db.set_value(
				ACCOUNT, account_name, {"last_sync_status": "Failed", "last_sync_error": message}, update_modified=False
			)
		except Exception:
			pass
		# Client errors are already scrubbed of the key; log the message only, never the traceback.
		frappe.logger("huf").warning(f"Billing sync failed for {account_name}: {message}")
		return {"account": account_name, "ok": False, "error": message}


def sync_all_accounts() -> dict:
	"""Scheduled daily job. No-op (and no network) when the flag is off."""
	if not is_enabled():
		return {"skipped": "disabled"}
	results = []
	for name in frappe.get_all(ACCOUNT, filters={"enabled": 1}, pluck="name"):
		results.append(sync_account(name))
	return {"accounts": results}


def test_account(account_name: str, client=None) -> dict:
	"""Fetch yesterday's costs without saving anything; returns counts only."""
	account = frappe.get_doc(ACCOUNT, account_name)
	try:
		client = client or _client_for(account)
		today = datetime.now(timezone.utc).date()
		fetched = client.fetch(today - timedelta(days=1), today)
	except Exception as exc:
		return {"ok": False, "error": str(exc)[:300]}
	return {"ok": True, "rows": len(fetched.rows), "skipped": fetched.skipped}
