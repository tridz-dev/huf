# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Cross-check the active price of each model against the other known price lists.

``run_price_check`` runs at the end of ``price_sync.sync_all_prices`` (inside try/except, so a
failure here never breaks price sync). It keeps one AI Price Discrepancy row per
(model, rate field, active source, other source), resolves rows that stop being flagged,
reopens ones that come back, and sends at most one digest per System Manager per day.
"""

import hashlib
import math
from datetime import datetime, timedelta

import frappe
from frappe import _

DOCTYPE = "AI Price Discrepancy"
FIELDS = ("input", "output", "cache_read", "cache_write")
DEFAULTS = {"tolerance_pct": 5.0, "tolerance_abs": 0.01, "lookback_days": 30}
MAX_DIFF_PCT = 99999.0
OPEN_STATUSES = ("Open", "Acknowledged")
_SOURCE_LABELS = {
	"custom": "Custom",
	"genai_prices": "genai-prices",
	"litellm": "LiteLLM",
	"models_dev": "models.dev",
}
_DIGEST_KEY = "huf:price_check:digest:{date}"
_DIGEST_TTL = 2 * 24 * 3600

try:
	from frappe.exceptions import DuplicateEntryError
except Exception:  # frappe-less test environments

	class DuplicateEntryError(Exception):
		pass



# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def discrepancy_name(model: str, field: str, active_source: str, other_source: str) -> str:
	raw = "|".join((model or "", field or "", active_source or "", other_source or ""))
	return "pd-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _num(value):
	try:
		return None if value is None else float(value)
	except (TypeError, ValueError):
		return None


def compare_rates(
	active_source: str,
	active_rates: dict | None,
	others: dict[str, dict | None],
	tolerance_pct: float = DEFAULTS["tolerance_pct"],
	tolerance_abs: float = DEFAULTS["tolerance_abs"],
) -> list[dict]:
	"""Flags where an other source disagrees with the active one.

	``diff_pct`` is capped at ``MAX_DIFF_PCT``; ``active_zero`` is true when the active rate is
	0 or missing, so a UI can say "active price is 0" instead of showing the capped number.

	Flag when ``abs_diff > tolerance_abs AND diff_pct > tolerance_pct`` (diff_pct is relative
	to the active rate). An active rate of 0 or missing is infinitely far from any other
	rate, so it is flagged as soon as the other rate exceeds ``tolerance_abs``. A blank
	active cache rate bills at the input rate, so that is what it is compared as.
	"""
	if not active_rates:
		return []
	active_input = _num(active_rates.get("input"))
	flags = []
	for other_source in sorted(others):
		other = others[other_source]
		if not other or other_source == active_source:
			continue
		for field in FIELDS:
			other_rate = _num(other.get(field))
			if other_rate is None:
				continue
			active_rate = _num(active_rates.get(field))
			if active_rate is None and field in ("cache_read", "cache_write"):
				active_rate = active_input
			abs_diff = abs((active_rate or 0.0) - other_rate)
			if abs_diff <= tolerance_abs:
				continue
			diff_pct = math.inf if not active_rate else abs_diff / active_rate * 100.0
			if diff_pct <= tolerance_pct:
				continue
			flags.append(
				{
					"field": field,
					"active_source": active_source,
					"active_rate": active_rate,
					"other_source": other_source,
					"other_rate": other_rate,
					"diff_pct": min(diff_pct, MAX_DIFF_PCT),
					"active_zero": not active_rate,
				}
			)
	return flags


def plan_changes(
	existing: dict[str, dict],
	flags_by_model: dict[str, list[dict]],
	scope_models: set[str],
	now: str,
) -> dict:
	"""Decide row changes. ``existing`` maps name -> {status, ai_model, ...}.

	``flags_by_model`` holds the flags of every model that was checked (an empty list means
	checked and clean); a model absent from it was not checked and its rows are left alone.
	New rows are only created for models in ``scope_models`` (enabled, recent runs); a model
	outside it is checked solely so its open rows can resolve.
	"""
	plan = {"create": [], "update": [], "reopen": [], "resolve": []}
	seen: set[str] = set()
	for model, flags in flags_by_model.items():
		for flag in flags:
			name = discrepancy_name(model, flag["field"], flag["active_source"], flag["other_source"])
			seen.add(name)
			row = existing.get(name)
			values = {k: flag[k] for k in ("active_rate", "other_rate", "diff_pct")}
			values["last_seen"] = now
			if row is None:
				if model in scope_models:
					plan["create"].append(
						{
							"name": name,
							"ai_model": model,
							**{k: v for k, v in flag.items() if k != "active_zero"},
							"first_seen": now,
							"last_seen": now,
							"status": "Open",
						}
					)
			elif row.get("status") == "Resolved":
				plan["reopen"].append({"name": name, **values})
			else:
				plan["update"].append({"name": name, **values})
	for name, row in existing.items():
		if (
			name not in seen
			and row.get("status") in OPEN_STATUSES
			and row.get("ai_model") in flags_by_model
		):
			plan["resolve"].append(name)
	return plan


def digest_lines(rows: list[dict]) -> list[str]:
	"""One sentence per model for the digest body."""
	by_model: dict[str, list[dict]] = {}
	for row in rows:
		by_model.setdefault(row["ai_model"], []).append(row)
	lines = []
	for model, items in by_model.items():
		active = _SOURCE_LABELS.get(items[0]["active_source"], items[0]["active_source"])
		others = sorted({_SOURCE_LABELS.get(i["other_source"], i["other_source"]) for i in items})
		lines.append(
			_(
				"Price for {0} in your active list ({1}) differs from {2}. Review and set a custom price if needed."
			).format(model, active, ", ".join(others))
		)
	return lines


# ---------------------------------------------------------------------------
# Data collection
# ---------------------------------------------------------------------------


def get_settings() -> dict:
	"""Price-check settings with defaults for unset fields.

	If the settings cannot be read at all (no database), the check is reported disabled.
	"""

	def read(field, default):
		value = frappe.db.get_single_value("Agent Settings", field)
		return default if value is None else value

	try:
		return {
			"enabled": int(read("price_check_enabled", 1) or 0) == 1,
			"tolerance_pct": float(read("price_check_tolerance_pct", DEFAULTS["tolerance_pct"]) or 0),
			"tolerance_abs": float(read("price_check_tolerance_abs", DEFAULTS["tolerance_abs"]) or 0),
			"lookback_days": int(read("price_check_lookback_days", DEFAULTS["lookback_days"]) or 0),
		}
	except Exception:
		return {"enabled": False, **{k: v for k, v in DEFAULTS.items()}}


def collect_rates(model_name: str) -> tuple[str, dict, dict] | None:
	"""``(active_source, active_rates, {other_source: rates})`` for a model, or None.

	None means there is nothing to compare (local or unpriced model). Mirrors the resolution
	of ``get_effective_pricing``: custom first, then the list order of the effective Price Source
	(model, else provider, else the global default).
	"""
	from huf.ai import cost_calculator as cc
	from huf.ai import price_sync

	meta = cc.get_model_price_meta(model_name)
	provider, brand = meta.get("provider"), meta.get("brand")
	litellm_name = model_name
	try:
		from huf.ai.providers.litellm import _normalize_model_name

		litellm_name = _normalize_model_name(model_name, provider or "", brand=brand)
	except Exception:
		pass

	available: dict[str, dict | None] = {}
	available["custom"] = cc.get_custom_rates(cc.get_model_pricing(model_name))
	available["litellm"] = cc.get_litellm_rates(litellm_name, model_name)
	found = price_sync.get_genai_entry(model_name, provider, brand, extra_names=(litellm_name,))
	available["genai_prices"] = found["rates"] if found else None
	available["models_dev"] = price_sync.get_modelsdev_rates(model_name, provider, brand, extra_names=(litellm_name,))
	genai_fresh = bool(price_sync.get_sync_meta().get("fresh"))
	modelsdev_fresh = bool(price_sync.get_modelsdev_meta().get("fresh"))

	active = None
	if available["custom"] is not None:
		active = "custom"
	else:
		for candidate in cc.price_list_order(meta["price_source"], genai_fresh, modelsdev_fresh):
			if available.get(candidate) is not None:
				active = candidate
				break
	if active is None:
		return None
	others = {k: v for k, v in available.items() if k != active and v is not None}
	return active, available[active], others


def price_source_level(model_name: str) -> str:
	"""Where the model's effective price source was chosen: model | provider | global."""
	from huf.ai import cost_calculator as cc

	level = cc.get_model_price_meta(model_name).get("price_source_level")
	return level if level in ("model", "provider", "global") else "global"


def models_in_scope(lookback_days: int) -> set[str]:
	cutoff = datetime.now() - timedelta(days=max(lookback_days, 0))
	rows = frappe.db.sql(
		"SELECT DISTINCT model FROM `tabAgent Run` WHERE creation >= %s AND model IS NOT NULL AND model != ''",
		(cutoff,),
	)
	return {r[0] for r in rows}


def _existing_rows() -> dict[str, dict]:
	rows = frappe.get_all(
		DOCTYPE,
		fields=["name", "ai_model", "status", "notified_on"],
		limit_page_length=0,
	)
	return {r["name"]: r for r in rows}


def _now() -> str:
	return frappe.utils.now()


# ---------------------------------------------------------------------------
# Job
# ---------------------------------------------------------------------------


def _apply(plan: dict, now: str) -> None:
	for item in plan["create"]:
		doc = frappe.new_doc(DOCTYPE)
		doc.update(item)
		try:
			doc.insert(ignore_permissions=True)
		except DuplicateEntryError:
			# A concurrent run created the same (deterministic) row first: refresh it instead.
			values = {k: item[k] for k in ("active_rate", "other_rate", "diff_pct", "last_seen")}
			frappe.db.set_value(DOCTYPE, item["name"], values, update_modified=False)
	for item in plan["update"]:
		name = item.pop("name")
		frappe.db.set_value(DOCTYPE, name, item, update_modified=False)
	for item in plan["reopen"]:
		name = item.pop("name")
		frappe.db.set_value(
			DOCTYPE,
			name,
			{**item, "status": "Open", "resolved_on": None, "notified_on": None},
			update_modified=False,
		)
	for name in plan["resolve"]:
		frappe.db.set_value(DOCTYPE, name, {"status": "Resolved", "resolved_on": now}, update_modified=False)


def run_price_check() -> dict:
	"""Check every in-scope model and update discrepancy rows. No-op when disabled."""
	settings = get_settings()
	if not settings["enabled"]:
		return {"skipped": "disabled"}
	existing = _existing_rows()
	scope = models_in_scope(settings["lookback_days"])
	open_models = {r["ai_model"] for r in existing.values() if r.get("status") in OPEN_STATUSES}
	flags_by_model: dict[str, list[dict]] = {}
	by_level: dict[str, int] = {}
	errors = 0
	for model in sorted(scope | open_models):
		try:
			if not frappe.db.exists("AI Model", model):
				flags_by_model[model] = []  # gone: its rows resolve
				continue
			collected = collect_rates(model)
			if collected is None:
				flags_by_model[model] = []
				continue
			active_source, active_rates, others = collected
			level = price_source_level(model)
			by_level[level] = by_level.get(level, 0) + 1
			flags_by_model[model] = compare_rates(
				active_source, active_rates, others, settings["tolerance_pct"], settings["tolerance_abs"]
			)
		except Exception:
			errors += 1
			frappe.log_error(title="Price check model", message=f"{model}\n{frappe.get_traceback()}")
	now = _now()
	plan = plan_changes(existing, flags_by_model, scope, now)
	_apply(plan, now)
	summary = {k: len(v) for k, v in plan.items()}
	summary.update({"checked": len(flags_by_model), "errors": errors, "by_level": by_level})
	try:
		summary["digest"] = send_digest()
	except Exception:
		frappe.log_error(title="Price check digest", message=frappe.get_traceback())
	return summary


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------


def system_manager_users() -> list[str]:
	try:
		from frappe.utils.user import get_users_with_role

		users = get_users_with_role("System Manager")
	except Exception:
		users = []
	return [u for u in users if u not in ("Administrator", "Guest")]


def _claim_digest(cache, key: str) -> bool:
	"""Atomically claim today's digest (SET NX with expiry); False if another run already did."""
	return bool(cache.set(cache.make_key(key), 1, nx=True, ex=_DIGEST_TTL))


def _release_digest(cache, key: str) -> None:
	try:
		cache.delete(cache.make_key(key))
	except Exception:
		pass


def send_digest() -> dict:
	"""One Notification Log per System Manager listing newly Open rows; once per day.

	The day is claimed atomically before anything is sent, and the rows are stamped as
	notified right away, so two overlapping runs cannot both notify.
	"""
	today = str(frappe.utils.today())
	key = _DIGEST_KEY.format(date=today)
	cache = frappe.cache()
	if not _claim_digest(cache, key):
		return {"sent": 0, "reason": "already sent today"}
	try:
		rows = frappe.get_all(
			DOCTYPE,
			filters={"status": "Open", "notified_on": ["is", "not set"]},
			fields=["name", "ai_model", "active_source", "other_source"],
			limit_page_length=0,
		)
		if not rows:
			_release_digest(cache, key)  # nothing sent: a later run today may still have news
			return {"sent": 0, "reason": "nothing new"}
		users = system_manager_users()
		if not users:
			_release_digest(cache, key)
			return {"sent": 0, "reason": "no System Manager"}
		for row in rows:
			frappe.db.set_value(DOCTYPE, row["name"], "notified_on", today, update_modified=False)
	except Exception:
		_release_digest(cache, key)
		raise
	lines = digest_lines(rows)
	from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

	subject = _("{0} price difference(s) found between your active price list and other lists").format(len(lines))
	body = "<ul>" + "".join(f"<li>{frappe.utils.escape_html(line)}</li>" for line in lines) + "</ul>"
	for user in users:
		enqueue_create_notification(
			[user],
			{
				"type": "Alert",
				"document_type": DOCTYPE,
				"subject": subject,
				"email_content": body,
				"from_user": "Administrator",
			},
		)
		frappe.publish_realtime(
			"huf_price_discrepancy", {"count": len(lines), "models": sorted({r["ai_model"] for r in rows})}, user=user
		)
	return {"sent": len(users), "rows": len(rows)}


# ---------------------------------------------------------------------------
# API (System Manager)
# ---------------------------------------------------------------------------

_LIST_FIELDS = [
	"name",
	"ai_model",
	"field",
	"active_source",
	"active_rate",
	"other_source",
	"other_rate",
	"diff_pct",
	"first_seen",
	"last_seen",
	"status",
	"resolved_on",
	"acknowledged_by",
]


def _with_active_zero(rows: list[dict]) -> list[dict]:
	"""Add ``active_zero`` (the active rate is 0 or missing; ``diff_pct`` is capped at 99999)."""
	for row in rows:
		row["active_zero"] = not _num(row.get("active_rate"))
	return rows


@frappe.whitelist()
def list_discrepancies(status: str | None = None, ai_model: str | None = None, include_resolved=0, limit: int = 100, start: int = 0):
	"""Discrepancy rows, newest first. Resolved rows are hidden unless asked for."""
	frappe.only_for("System Manager")
	filters: dict = {}
	if status:
		if status not in ("Open", "Acknowledged", "Resolved"):
			frappe.throw(_("Invalid status"))
		filters["status"] = status
	elif not int(include_resolved or 0):
		filters["status"] = ["!=", "Resolved"]
	if ai_model:
		filters["ai_model"] = ai_model
	rows = frappe.get_all(
		DOCTYPE,
		filters=filters,
		fields=_LIST_FIELDS,
		order_by="last_seen desc",
		limit_start=int(start or 0),
		limit_page_length=min(int(limit or 100), 500),
	)
	return _with_active_zero(rows)


@frappe.whitelist(methods=["POST"])
def acknowledge(name: str | None = None, names=None):
	"""Mark rows Acknowledged (kept, not re-notified)."""
	frappe.only_for("System Manager")
	if isinstance(names, str):
		names = frappe.parse_json(names)
	targets = list(names or ([name] if name else []))
	if not targets:
		frappe.throw(_("Name is required"))
	done = []
	for target in targets:
		status = frappe.db.get_value(DOCTYPE, target, "status")
		if status not in ("Open", "Acknowledged"):
			continue
		values = {"status": "Acknowledged", "acknowledged_by": frappe.session.user}
		if not frappe.db.get_value(DOCTYPE, target, "notified_on"):
			values["notified_on"] = str(frappe.utils.today())
		frappe.db.set_value(DOCTYPE, target, values)
		done.append(target)
	return {"acknowledged": done}


@frappe.whitelist()
def get_model_discrepancies(ai_model: str):
	"""Open and acknowledged discrepancies for one model (for the model's price panel)."""
	frappe.only_for("System Manager")
	rows = frappe.get_all(
		DOCTYPE,
		filters={"ai_model": ai_model, "status": ["in", list(OPEN_STATUSES)]},
		fields=_LIST_FIELDS,
		order_by="field asc",
		limit_page_length=50,
	)
	return _with_active_zero(rows)
