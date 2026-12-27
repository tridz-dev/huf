"""Meta's template library: input checks (pure) and the send-time parameter type check.

Graph shapes (Meta docs, "Template Library"): ``GET /message_template_library`` filters ``search, topic, usecase,
industry, language, name``; each entry has ``name, language, category, topic, usecase, industry, header, body,
body_params, body_param_types, buttons, id``. ``POST /{waba}/message_templates`` with ``name, language,
category: UTILITY, library_template_name`` and optional ``library_template_body_inputs`` and
``library_template_button_inputs`` (and no ``components``). A template made this way is checked by Meta at send
time by parameter type: ``TEXT, ADDRESS, AMOUNT, DATE, PHONE_NUMBER, EMAIL, NUMBER``. Huf checks the same before
the Graph call so the caller gets a plain message instead of a Meta failure.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

BODY_BOOLEANS = ("add_contact_number", "add_learn_more_link", "add_security_recommendation", "add_track_package_link")
BUTTON_TYPES = ("QUICK_REPLY", "URL", "PHONE_NUMBER", "OTP", "MPM", "CATALOG", "FLOW", "VOICE_CALL", "APP")
OTP_TYPES = ("COPY_CODE", "ONE_TAP", "ZERO_TAP")
PARAM_TYPES = ("TEXT", "ADDRESS", "AMOUNT", "DATE", "PHONE_NUMBER", "EMAIL", "NUMBER")
LIBRARY_FILTERS = ("search", "topic", "usecase", "industry", "language", "name")

_NAME_RE = re.compile(r"^[a-z0-9_]{1,512}$")
_PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()\-]{4,24}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_AMOUNT_RE = re.compile(r"^-?\d{1,3}(,\d{3})*(\.\d+)?$|^-?\d+(\.\d+)?$")


def _e(field: str, code: str, message: str) -> dict[str, str]:
	return {"field": field, "code": code, "message": message}


def _http(url: Any) -> bool:
	return isinstance(url, str) and re.match(r"^https?://[^\s]+$", url) is not None


def _check_button(i: int, button: Any) -> list[dict[str, str]]:
	field = f"library_template_button_inputs[{i}]"
	if not isinstance(button, dict):
		return [_e(field, "not_an_object", "Each button input must be an object.")]
	kind = str(button.get("type") or "").upper()
	if kind not in BUTTON_TYPES:
		return [_e(f"{field}.type", "bad_type", "Button type must be one of " + ", ".join(BUTTON_TYPES) + ".")]
	if kind == "URL":
		url = button.get("url") if isinstance(button.get("url"), dict) else {}
		base = url.get("base_url")
		problems = []
		if not _http(str(base or "").replace("{{1}}", "x")):
			problems.append(_e(f"{field}.url.base_url", "bad_url", "A URL button needs a base_url that starts with http:// or https://."))
		if "{{1}}" in str(base or "") and not _http(url.get("url_suffix_example")):
			problems.append(_e(f"{field}.url.url_suffix_example", "bad_url", "A URL with {{1}} needs url_suffix_example: a full example URL."))
		return problems
	if kind == "PHONE_NUMBER" and not _PHONE_RE.match(str(button.get("phone_number") or "")):
		return [_e(f"{field}.phone_number", "bad_phone", "A phone button needs phone_number like +16315551010.")]
	if kind == "OTP" and str(button.get("otp_type") or "").upper() not in OTP_TYPES:
		return [_e(f"{field}.otp_type", "bad_otp_type", "otp_type must be one of " + ", ".join(OTP_TYPES) + ".")]
	return []


def validate_library_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
	"""Check a create-from-library payload. Returns ``(clean, errors)``; ``clean`` is the Graph body without secrets.

	Accepts ``template_name`` (or ``name``), ``language_code`` (or ``language``), ``library_template_name``,
	``library_template_body_inputs`` and ``library_template_button_inputs``. ``category`` may be omitted
	(it is UTILITY) and ``components`` or body text are refused: the library template's content is fixed.
	"""
	errors: list[dict[str, str]] = []
	name = str(payload.get("template_name") or payload.get("name") or "")
	language = str(payload.get("language_code") or payload.get("language") or "")
	library_name = str(payload.get("library_template_name") or "")
	if not _NAME_RE.match(name):
		errors.append(_e("template_name", "invalid_name", "Name must be 1-512 characters of lowercase letters, digits and underscores."))
	if not language:
		errors.append(_e("language_code", "invalid_language", "language_code is required."))
	if not library_name:
		errors.append(_e("library_template_name", "required", "library_template_name is required."))
	if str(payload.get("category") or "UTILITY").upper() != "UTILITY":
		errors.append(_e("category", "invalid_category", "A template from Meta's library must be UTILITY."))
	for key in ("components", "template", "header", "footer", "buttons"):
		if payload.get(key):
			errors.append(_e(key, "not_allowed", "A library template has fixed content; send only the library inputs."))
	body_inputs = payload.get("library_template_body_inputs")
	clean_body: dict[str, Any] = {}
	if body_inputs not in (None, "", {}):
		if not isinstance(body_inputs, dict):
			errors.append(_e("library_template_body_inputs", "not_an_object", "Body inputs must be an object."))
		else:
			for key, value in body_inputs.items():
				if key in BODY_BOOLEANS and isinstance(value, bool):
					clean_body[key] = value
				elif key == "code_expiration_minutes" and isinstance(value, int) and not isinstance(value, bool) and value > 0:
					clean_body[key] = value
				else:
					errors.append(_e(f"library_template_body_inputs.{key}", "bad_input", "Allowed: " + ", ".join(BODY_BOOLEANS) + " (true or false) and code_expiration_minutes (a positive whole number)."))
	buttons = payload.get("library_template_button_inputs")
	clean_buttons: list[Any] = []
	if buttons not in (None, "", []):
		if not isinstance(buttons, list):
			errors.append(_e("library_template_button_inputs", "not_a_list", "Button inputs must be a list."))
		else:
			for i, button in enumerate(buttons):
				errors.extend(_check_button(i, button))
			clean_buttons = buttons
	body: dict[str, Any] = {"name": name, "language": language, "category": "UTILITY", "library_template_name": library_name}
	if clean_body:
		body["library_template_body_inputs"] = clean_body
	if clean_buttons:
		body["library_template_button_inputs"] = clean_buttons
	return body, errors


def button_count_problem(entry: dict[str, Any], inputs: list[Any]) -> dict[str, str] | None:
	"""Meta wants one input per URL or phone button of the library entry, in order."""
	wanted = [b for b in entry.get("buttons") or [] if isinstance(b, dict) and str(b.get("type") or "").upper() in ("URL", "PHONE_NUMBER")]
	if len(wanted) != len(inputs or []):
		return _e("library_template_button_inputs", "button_inputs_mismatch",
			f"This library template has {len(wanted)} button(s) that need an input; {len(inputs or [])} given.")
	return None


def _bad_amount(value: str) -> bool:
	if not _AMOUNT_RE.match(value):
		return True
	try:
		Decimal(value.replace(",", ""))
	except InvalidOperation:
		return True
	return False


def _bad_date(value: str) -> bool:
	for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%d %b %Y"):
		try:
			datetime.strptime(value, fmt)
			return False
		except ValueError:
			continue
	return True


_RULES = {
	"AMOUNT": (_bad_amount, "must be a number like 86.00"),
	"NUMBER": (lambda v: not re.match(r"^-?\d+$", v), "must be a whole number like 12"),
	"DATE": (_bad_date, "must be a date like 2026-12-31"),
	"PHONE_NUMBER": (lambda v: not _PHONE_RE.match(v), "must be a phone number like +16315551010"),
	"EMAIL": (lambda v: not _EMAIL_RE.match(v), "must be an email address like name@example.com"),
}


def check_parameters(types: list[str] | None, values: Any) -> list[dict[str, str]]:
	"""Errors for ``values`` (the body parameters of a send, in order) against a library entry's ``types``.

	A blank value is refused for every type. A dict of named values is checked in key order.
	"""
	if not types:
		return []
	items = list(values.values()) if isinstance(values, dict) else list(values or [])
	errors = []
	for i, kind in enumerate(types):
		kind = str(kind or "TEXT").upper().replace(" ", "_")
		field = f"body_params[{i}]"
		raw = items[i] if i < len(items) else None
		raw = raw.get("text", raw.get("value")) if isinstance(raw, dict) else raw
		if isinstance(raw, date):
			raw = raw.isoformat()
		value = str(raw if raw is not None else "").strip()
		if not value:
			errors.append(_e(field, "blank_parameter", f"Parameter {i + 1} ({kind.lower().replace('_', ' ')}) cannot be blank."))
			continue
		rule = _RULES.get(kind)
		if rule and rule[0](value):
			errors.append(_e(field, "bad_parameter", f"Parameter {i + 1} {rule[1]}."))
	return errors


def stored_types(gateway: str, template: str, language: str) -> list[str] | None:
	"""Parameter types of a library template Huf created or synced for the gateway; None when it is not one."""
	import json

	import frappe

	raw = frappe.db.get_value(
		"Huf WhatsApp Template", {"gateway": gateway, "template_name": template, "language": language}, "library_params"
	)
	try:
		types = json.loads(raw) if raw else None
	except ValueError:
		return None
	return [str(t) for t in types] if isinstance(types, list) else None


def library_param_errors(gateway: str | None, template: str, language: str, params: Any) -> list[dict[str, str]]:
	"""Errors for a send of ``template`` when it is a library template Huf knows; ``[]`` otherwise (never raises)."""
	try:
		types = stored_types(gateway, template, language) if gateway else None
		return check_parameters(types, params)
	except Exception:
		return []
