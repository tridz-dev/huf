# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Negotiated discounts configured on an AI Provider ("Pricing agreement").

Precedence (first match wins, no stacking across levels):
  model-specific row > provider-wide row (no ai_model) > header settings.
Only rules valid on the run date match. Rules only affect runs priced after
they are saved; historical runs are never re-priced.
"""

from datetime import date, datetime

import frappe

_CACHE_PREFIX = "huf_provider_discount:"
_CACHE_TTL = 600
RATE_FIELDS = (
	("input", "input_per_1m"),
	("output", "output_per_1m"),
	("cache_read", "cached_input_per_1m"),
	("cache_write", "cache_write_per_1m"),
)


def _iso(value) -> str | None:
	if not value:
		return None
	if isinstance(value, (date, datetime)):
		return value.isoformat()[:10]
	return str(value)[:10]


def _num(value):
	try:
		return None if value is None else float(value)
	except (TypeError, ValueError):
		return None


def _row_to_rule(row, rule_ref: str, level: str) -> dict | None:
	kind = row.get("discount_type")
	rule = {
		"valid_from": _iso(row.get("valid_from")),
		"valid_to": _iso(row.get("valid_to")),
		"rule_ref": rule_ref,
		"level": level,
		"ai_model": row.get("ai_model") or None,
	}
	if kind == "Percent":
		rule["type"] = "percent"
		rule["percent"] = _num(row.get("percent")) or 0.0
		return rule
	if kind == "Negotiated rates":
		rule["type"] = "rates"
		rates = {}
		for key, field in RATE_FIELDS:
			value = _num(row.get(field))
			rates[key] = value if value else None  # blank/0 falls back to the list rate
		rule["rates"] = rates
		return rule
	return None


def _load_config(provider: str) -> dict | None:
	"""Plain-dict view of the provider's pricing agreement (cached, cleared on provider save)."""
	cache_key = _CACHE_PREFIX + provider
	try:
		cached = frappe.cache().get_value(cache_key)
		if isinstance(cached, dict):
			return cached or None
	except Exception:
		pass
	config: dict = {}
	try:
		doc = frappe.db.get_value(
			"AI Provider",
			provider,
			[
				"discount_type",
				"discount_percent",
				"valid_from",
				"valid_to",
				"apply_discount_to_provider_reported",
			],
			as_dict=True,
		)
		if doc:
			rows = frappe.get_all(
				"AI Pricing Discount",
				filters={"parent": provider, "parenttype": "AI Provider"},
				fields=["name", "ai_model", "discount_type", "percent", "valid_from", "valid_to"]
				+ [field for _, field in RATE_FIELDS],
				order_by="idx asc",
			)
			header = None
			if doc.get("discount_type") == "Percent":
				header = _row_to_rule(
					{
						"discount_type": "Percent",
						"percent": doc.get("discount_percent"),
						"valid_from": doc.get("valid_from"),
						"valid_to": doc.get("valid_to"),
					},
					provider,
					"provider_header",
				)
			config = {
				"apply_to_provider_reported": bool(doc.get("apply_discount_to_provider_reported")),
				"header": header,
				"rows": [r for r in (_row_to_rule(row, f"{provider}/{row['name']}", "row") for row in rows) if r],
			}
	except Exception:
		return None
	try:
		frappe.cache().set_value(cache_key, config, expires_in_sec=_CACHE_TTL)
	except Exception:
		pass
	return config or None


def _valid_on(rule: dict, on_date: str) -> bool:
	if rule.get("valid_from") and on_date < rule["valid_from"]:
		return False
	if rule.get("valid_to") and on_date > rule["valid_to"]:
		return False
	return True


def select_rule(config: dict | None, model_name: str | None, on_date) -> dict | None:
	"""Pure precedence logic: model row > provider-wide row > header."""
	if not config:
		return None
	day = _iso(on_date) or _iso(date.today())
	rows = [r for r in config.get("rows") or [] if _valid_on(r, day)]
	for rule in rows:
		if model_name and rule.get("ai_model") == model_name:
			return rule
	for rule in rows:
		if not rule.get("ai_model"):
			return rule
	header = config.get("header")
	if header and _valid_on(header, day):
		return header
	return None


def resolve_discount(provider: str | None, model_name: str | None, on_date=None) -> dict | None:
	"""The rule that applies to ``model_name`` on ``on_date`` (default today), or None.

	Result keys: type ("percent" | "rates"), percent / rates, rule_ref, level,
	apply_to_provider_reported.
	"""
	if not provider:
		return None
	config = _load_config(provider)
	rule = select_rule(config, model_name, on_date)
	if not rule:
		return None
	out = dict(rule)
	out["apply_to_provider_reported"] = bool(config.get("apply_to_provider_reported"))
	return out


def provider_reported_flag(provider: str | None) -> bool:
	if not provider:
		return False
	config = _load_config(provider)
	return bool(config and config.get("apply_to_provider_reported"))


def invalidate_provider_discount(provider: str):
	if not provider:
		return
	try:
		frappe.cache().delete_key(_CACHE_PREFIX + provider)
	except Exception:
		pass
