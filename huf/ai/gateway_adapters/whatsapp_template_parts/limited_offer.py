# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Limited-time-offer (LTO) template helpers (validate, build, read, send params). Split from whatsapp_templates.

verified: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/marketing-templates/limited-time-offer-templates
(read 2026-11-29): MARKETING only; no footer; ``limited_time_offer.text`` max 16 characters; ``has_expiration`` optional
boolean; header optional on Meta's side, IMAGE or VIDEO (HUF product rule: required); body max 600; copy-code example max 15;
at send time the ``limited_time_offer`` component carries ``expiration_time_ms`` (UNIX ms). Meta documents no maximum distance
for the expiry: ``LTO_MAX_AHEAD_MS`` is a HUF sanity cap against a seconds/ms or year typo, not a Meta limit.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from huf.ai.gateway_adapters import whatsapp_templates as wt

LTO_TEXT_MAX = 16  # verified: LTO docs
LTO_BODY_MAX = 600  # verified: LTO docs
LTO_COPY_CODE_MAX = 15  # verified: LTO docs
LTO_HEADER_TYPES = ("IMAGE", "VIDEO")
LTO_MAX_AHEAD_MS = 366 * 24 * 3600 * 1000  # HUF sanity cap (Meta documents none)
_MS_FLOOR = 100_000_000_000  # anything below this (year 1973 in ms) is almost certainly seconds


def validate(
	payload: dict[str, Any], category: str, header_type: str, footer: str, body: str, buttons: list[dict[str, Any]], has_cards: bool
) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
	"""Validate the ``limited_time_offer`` of a create payload. Returns ``({text, has_expiration} | None, errors)``.

	Stable codes: ``lto_invalid``, ``lto_multiple``, ``lto_text_required``, ``lto_text_too_long``, ``lto_text_invalid``,
	``lto_category_marketing_only``, ``lto_header_type``, ``lto_footer_not_allowed``, ``lto_carousel_not_allowed``,
	``lto_body_too_long``, ``lto_buttons_required``, ``lto_copy_code_too_long``.
	"""
	raw = payload.get("limited_time_offer")
	if raw in (None, "", [], {}):
		return None, []
	errors: list[dict[str, str]] = []
	if isinstance(raw, (list, tuple)):
		if len(raw) > 1:
			return None, [wt._e("limited_time_offer", "lto_multiple", "A template can have only one limited_time_offer component.")]
		raw = raw[0]
	if not isinstance(raw, dict):
		return None, [wt._e("limited_time_offer", "lto_invalid", "limited_time_offer must be an object {text, has_expiration}.")]
	text = raw.get("text")
	has_expiration = raw.get("has_expiration", True)
	if not isinstance(has_expiration, bool):
		errors.append(wt._e("limited_time_offer.has_expiration", "lto_invalid", "has_expiration must be true or false."))
	if not isinstance(text, str) or not text.strip():
		errors.append(wt._e("limited_time_offer.text", "lto_text_required", "The offer text is required."))
		text = ""
	else:
		text = text.strip()
		if len(text) > LTO_TEXT_MAX:
			errors.append(wt._e("limited_time_offer.text", "lto_text_too_long", f"Offer text is {len(text)} characters; the limit is {LTO_TEXT_MAX}."))
		if any(ch in text for ch in "\n\r\t") or "{{" in text:
			errors.append(wt._e("limited_time_offer.text", "lto_text_invalid", "Offer text must be one line without variables."))
	if category != "MARKETING":
		errors.append(wt._e("category", "lto_category_marketing_only", "Limited-time-offer templates must use the MARKETING category."))
	if header_type not in LTO_HEADER_TYPES:
		errors.append(wt._e("header_type", "lto_header_type", "A limited-time-offer template needs an IMAGE or VIDEO header."))
	if footer:
		errors.append(wt._e("footer", "lto_footer_not_allowed", "Limited-time-offer templates cannot have a footer."))
	if has_cards:
		errors.append(wt._e("cards", "lto_carousel_not_allowed", "A limited-time-offer template cannot be a carousel."))
	if len(body) > LTO_BODY_MAX:
		errors.append(wt._e("body", "lto_body_too_long", f"Body is {len(body)} characters; the limit with a limited-time offer is {LTO_BODY_MAX}."))
	if has_expiration is not False and not (
		len(buttons) >= 2 and buttons[0].get("type") == "COPY_CODE" and buttons[1].get("type") == "URL"
	):
		# verified live 2026-11-29: Meta 100/2388191 "COPY_CODE is required at index 0" and "URL is required at index 1
		# when limited-time offer is present" (checked one after the other)
		errors.append(wt._e("buttons", "lto_buttons_required", "A limited-time offer with an expiration needs a COPY_CODE button first and a URL button second."))
	for i, b in enumerate(buttons):
		if b.get("type") == "COPY_CODE" and len(str(b.get("example") or "")) > LTO_COPY_CODE_MAX:
			errors.append(wt._e(f"buttons[{i}].example", "lto_copy_code_too_long", f"The copy-code example is limited to {LTO_COPY_CODE_MAX} characters."))
	return {"text": text, "has_expiration": has_expiration is not False}, errors


def build_component(lto: dict[str, Any]) -> dict[str, Any]:
	"""Meta ``limited_time_offer`` create component."""
	return {"type": "limited_time_offer", "limited_time_offer": {"text": lto["text"], "has_expiration": bool(lto.get("has_expiration", True))}}


def definition(components: Any) -> dict[str, Any] | None:
	"""``{text, has_expiration}`` of a Meta components list (``None`` when it has no LTO component)."""
	for comp in components if isinstance(components, list) else []:
		if isinstance(comp, dict) and str(comp.get("type") or "").lower() == "limited_time_offer":
			inner = comp.get("limited_time_offer") if isinstance(comp.get("limited_time_offer"), dict) else {}
			return {"text": str(inner.get("text") or ""), "has_expiration": inner.get("has_expiration") is not False}
	return None


def _check_expiry_ms(value: Any, now: int, errors: list[dict[str, str]], field: str) -> int | None:
	"""Validate an absolute ``expiration_time_ms`` (future, in ms, within the sanity cap); the value or ``None``."""
	if isinstance(value, str) and value.strip().isdigit():
		value = int(value.strip())
	if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
		errors.append(wt._e(field, "lto_expiry_invalid", "expiration_time_ms must be a positive integer (UNIX time in milliseconds)."))
	elif value < _MS_FLOOR:
		errors.append(wt._e(field, "lto_expiry_not_ms", "expiration_time_ms looks like seconds; it must be UNIX time in milliseconds."))
	elif value <= now:
		errors.append(wt._e(field, "lto_expiry_past", "expiration_time_ms must be in the future."))
	elif value - now > LTO_MAX_AHEAD_MS:
		errors.append(wt._e(field, "lto_expiry_too_far", "expiration_time_ms is more than a year ahead."))
	else:
		return value
	return None


def build_send_component(
	lto_def: dict[str, Any], params: Any, errors: list[dict[str, str]], now_ms: int | None = None
) -> dict[str, Any] | None:
	"""Graph ``limited_time_offer`` send component from ``{"expiration_time_ms": <future UNIX ms>}`` (or the bare number).

	Stable codes: ``lto_expiry_required``, ``lto_expiry_invalid``, ``lto_expiry_not_ms``, ``lto_expiry_past``, ``lto_expiry_too_far``.
	Errors name the ``limited_time_offer`` argument. Returns ``None`` (no component) when the template has ``has_expiration`` false.
	"""
	field = "limited_time_offer"
	if not lto_def.get("has_expiration", True):
		if params not in (None, "", {}, []):
			errors.append(wt._e(field, "lto_not_expected", "This limited-time offer has no expiration; send no limited_time_offer."))
		return None
	value = params.get("expiration_time_ms") if isinstance(params, dict) else params
	if value in (None, "", [], {}):
		errors.append(wt._e(f"{field}.expiration_time_ms", "lto_expiry_required", "This template has a limited-time offer; provide expiration_time_ms (UNIX time in milliseconds)."))
		return None
	now = int(time.time() * 1000) if now_ms is None else now_ms
	ms = _check_expiry_ms(value, now, errors, f"{field}.expiration_time_ms")
	if ms is None:
		return None
	return {"type": "limited_time_offer", "parameters": [{"type": "limited_time_offer", "limited_time_offer": {"expiration_time_ms": ms}}]}


_EXPIRY_KEYS = ("expiration_time_ms", "expires_at", "expires_in_minutes")
_MINUTE_MS = 60_000


def _site_tz() -> Any:
	"""Timezone applied to a naive datetime: the site's system timezone (UTC when unreadable)."""
	try:
		import frappe
		from zoneinfo import ZoneInfo

		return ZoneInfo(frappe.utils.get_system_timezone())
	except Exception:
		return timezone.utc


def _minutes(value: Any) -> float | None:
	if isinstance(value, bool):
		return None
	if isinstance(value, (int, float)):
		return float(value)
	if isinstance(value, str):
		try:
			return float(value.strip())
		except ValueError:
			return None
	return None


def resolve_expiry(value: Any, now_ms: int | None = None) -> tuple[dict[str, int] | None, list[dict[str, str]]]:
	"""Turn a caller's expiry into ``{"expiration_time_ms": <future UNIX ms>}``, validated; ``(None, [])`` when none was given.

	Accepted (the broadcast config and the agent tool share this): an ISO 8601 datetime string (a naive one is read in the
	site timezone); a number, or numeric string, of minutes from ``now_ms``; or a dict with exactly one of
	``expires_at`` (ISO datetime), ``expires_in_minutes`` or ``expiration_time_ms`` (absolute UNIX ms). The relative
	forms are computed from ``now_ms`` (the real clock by default), so call this at send time. Errors name the
	``limited_time_offer`` argument; codes: ``lto_invalid``, ``lto_expiry_ambiguous``, plus those of ``build_send_component``.
	"""
	field = "limited_time_offer"
	errors: list[dict[str, str]] = []
	if value is None or (isinstance(value, (str, list, dict)) and not value) or (isinstance(value, str) and not value.strip()):
		return None, errors
	if isinstance(value, str) and value.strip().startswith("{"):
		try:
			value = json.loads(value)
		except ValueError:
			return None, [wt._e(field, "lto_invalid", "limited_time_offer is not valid JSON.")]
	now = int(time.time() * 1000) if now_ms is None else now_ms
	if isinstance(value, dict):
		unknown = [k for k in value if k not in _EXPIRY_KEYS]
		given = [k for k in _EXPIRY_KEYS if value.get(k) not in (None, "")]
		if unknown:
			return None, [wt._e(field, "lto_invalid", f"Unknown limited_time_offer key(s): {', '.join(sorted(map(str, unknown)))}. Use one of {', '.join(_EXPIRY_KEYS)}.")]
		if len(given) > 1:
			return None, [wt._e(field, "lto_expiry_ambiguous", f"Give exactly one of {', '.join(_EXPIRY_KEYS)}.")]
		if not given:
			return None, []
		key, raw = given[0], value[given[0]]
	else:
		raw = value
		key = "expires_in_minutes" if _minutes(value) is not None else "expires_at"
	sub = f"{field}.{key}"
	if key == "expiration_time_ms":
		ms = _check_expiry_ms(raw, now, errors, sub)
	elif key == "expires_in_minutes":
		minutes = _minutes(raw)
		if minutes is None or minutes <= 0 or minutes != minutes or minutes == float("inf"):
			return None, [wt._e(sub, "lto_expiry_invalid", "Minutes from now must be a positive number.")]
		ms = _check_expiry_ms(now + int(minutes * _MINUTE_MS), now, errors, sub)
	else:
		text = str(raw).strip()
		try:
			when = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text)  # 3.10 has no "Z"
		except (TypeError, ValueError):
			return None, [wt._e(sub, "lto_expiry_invalid", "Give an ISO 8601 datetime (e.g. 2026-12-31T18:00:00+05:30) or a number of minutes from now.")]
		if when.tzinfo is None:
			when = when.replace(tzinfo=_site_tz())
		ms = _check_expiry_ms(int(when.timestamp() * 1000), now, errors, sub)
	return ({"expiration_time_ms": ms} if ms is not None else None), errors
