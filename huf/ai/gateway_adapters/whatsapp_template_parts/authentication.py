# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""AUTHENTICATION (OTP) template helpers. Split from whatsapp_templates."""

from __future__ import annotations

import re
from typing import Any

from huf.ai.gateway_adapters import whatsapp_templates as wt


def _validate_authentication(payload: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
	"""Spec for an AUTHENTICATION template (fixed Meta format, copy-code button)."""
	errors: list[dict[str, str]] = []
	for key, label in (("header", "header"), ("header_type", "header"), ("footer", "footer"), ("buttons", "buttons")):
		if payload.get(key) not in (None, "", [], {}):
			errors.append(wt._e(key, "not_allowed", f"Authentication templates have a fixed format and no custom {label}."))
	if wt._ttl_value(payload) is not None:
		errors.append(wt._e("ttl_seconds", "ttl_not_allowed", "ttl_seconds can only be set on UTILITY templates."))
	recommendation = payload.get("add_security_recommendation")
	if recommendation is None:
		recommendation = False
	if not isinstance(recommendation, bool):
		errors.append(wt._e("add_security_recommendation", "invalid", "add_security_recommendation must be true or false."))
		recommendation = False
	expiry = payload.get("code_expiration_minutes")
	if expiry == "":
		expiry = None
	if expiry is not None:
		if isinstance(expiry, bool) or not isinstance(expiry, int):
			errors.append(wt._e("code_expiration_minutes", "invalid_expiry", "code_expiration_minutes must be an integer."))
			expiry = None
		elif not wt.OTP_EXPIRY_MIN <= expiry <= wt.OTP_EXPIRY_MAX:
			errors.append(
				wt._e("code_expiration_minutes", "expiry_out_of_range", f"code_expiration_minutes must be {wt.OTP_EXPIRY_MIN}-{wt.OTP_EXPIRY_MAX}.")
			)
	button_text = str(payload.get("otp_button_text") or wt.OTP_BUTTON_TEXT_DEFAULT).strip()
	if len(button_text) > wt.BUTTON_TEXT_MAX:
		errors.append(wt._e("otp_button_text", "too_long", f"Button text is {len(button_text)} characters; the limit is {wt.BUTTON_TEXT_MAX}."))
	otp_type, apps, autofill, terms = _validate_otp_type(payload, errors)
	declared = str(payload.get("parameter_format") or "").strip().upper()
	if declared and declared != "POSITIONAL":
		errors.append(wt._e("parameter_format", "parameter_format_mismatch", "Authentication templates use a positional code variable."))
	spec = {
		"body": wt.OTP_BODY + (wt.OTP_BODY_SECURITY if recommendation else ""),
		"parameter_format": "POSITIONAL",
		"sample_values": [],
		"named_samples": [],
		"header_type": "",
		"header_text": "",
		"header_sample": "",
		"header_variable": "",
		"header_handle": "",
		"footer": f"This code expires in {expiry} minutes." if isinstance(expiry, int) else "",
		"buttons": [],
		"category": "AUTHENTICATION",
		"ttl_seconds": None,
		"notes": [],
		"add_security_recommendation": recommendation,
		"code_expiration_minutes": expiry if isinstance(expiry, int) else None,
		"otp_button_text": button_text,
		"otp_type": otp_type,
		"supported_apps": apps,
		"autofill_text": autofill,
		"zero_tap_terms_accepted": terms,
	}
	return spec, errors


OTP_TYPES = ("COPY_CODE", "ONE_TAP", "ZERO_TAP")
OTP_SUPPORTED_APPS_MAX = 5
OTP_PACKAGE_NAME_MAX = 224
OTP_AUTOFILL_TEXT_MAX = 25
_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
_SIGNATURE_RE = re.compile(r"^[A-Za-z0-9+/]{11}$")


def _validate_otp_type(payload: dict[str, Any], errors: list[dict[str, str]]) -> tuple[str, list[dict[str, str]], str, bool]:
	"""``otp_type`` (COPY_CODE default, ONE_TAP, ZERO_TAP) and its Android handshake fields (Meta schema, G-24).

	ONE_TAP and ZERO_TAP need ``supported_apps`` (1-5 ``{package_name, signature_hash}``; hash is the 11-character
	app signature hash). ZERO_TAP also needs ``zero_tap_terms_accepted: true``. ``autofill_text`` is optional."""
	otp_type = str(payload.get("otp_type") or "COPY_CODE").strip().upper()
	if otp_type not in OTP_TYPES:
		errors.append(wt._e("otp_type", "invalid", "otp_type must be COPY_CODE, ONE_TAP or ZERO_TAP."))
		return "COPY_CODE", [], "", False
	if otp_type == "COPY_CODE":
		for key in ("supported_apps", "autofill_text", "zero_tap_terms_accepted"):
			if payload.get(key) not in (None, "", [], False):
				errors.append(wt._e(key, "not_allowed", f"{key} applies only to ONE_TAP or ZERO_TAP codes."))
		return otp_type, [], "", False
	raw = payload.get("supported_apps")
	apps: list[dict[str, str]] = []
	if not isinstance(raw, list) or not raw:
		errors.append(wt._e("supported_apps", "required", "One-tap and zero-tap codes need at least one Android app (package name and signature hash)."))
	elif len(raw) > OTP_SUPPORTED_APPS_MAX:
		errors.append(wt._e("supported_apps", "too_many", f"At most {OTP_SUPPORTED_APPS_MAX} apps."))
	else:
		for i, app in enumerate(raw):
			app = app if isinstance(app, dict) else {}
			package = str(app.get("package_name") or "").strip()
			signature = str(app.get("signature_hash") or "").strip()
			if not package or len(package) > OTP_PACKAGE_NAME_MAX or not _PACKAGE_RE.match(package):
				errors.append(wt._e(f"supported_apps[{i}].package_name", "invalid", "Use an Android package name such as com.example.app."))
			if not _SIGNATURE_RE.match(signature):
				errors.append(wt._e(f"supported_apps[{i}].signature_hash", "invalid", "The app signature hash is 11 characters."))
			apps.append({"package_name": package, "signature_hash": signature})
	autofill = str(payload.get("autofill_text") or "").strip()
	if len(autofill) > OTP_AUTOFILL_TEXT_MAX:
		errors.append(wt._e("autofill_text", "too_long", f"Autofill text is limited to {OTP_AUTOFILL_TEXT_MAX} characters."))
	terms = payload.get("zero_tap_terms_accepted") is True
	if otp_type == "ZERO_TAP" and not terms:
		errors.append(wt._e("zero_tap_terms_accepted", "required", "Zero-tap codes need Meta's zero-tap terms accepted."))
	return otp_type, apps, autofill, terms if otp_type == "ZERO_TAP" else False


def otp_button(spec: dict[str, Any], default_text: str) -> dict[str, Any]:
	"""The Graph OTP button for an authentication spec."""
	otp_type = spec.get("otp_type") or "COPY_CODE"
	button: dict[str, Any] = {"type": "OTP", "otp_type": otp_type, "text": spec.get("otp_button_text") or default_text}
	if otp_type in ("ONE_TAP", "ZERO_TAP"):
		if spec.get("autofill_text"):
			button["autofill_text"] = spec["autofill_text"]
		button["supported_apps"] = [dict(a) for a in spec.get("supported_apps") or []]
		if otp_type == "ZERO_TAP":
			button["zero_tap_terms_accepted"] = True
	return button


def build_otp_components(code: Any) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
	"""Send components for an authentication template: the code as the body parameter and as
	the copy-code (url) button parameter. The code is never echoed into error messages."""
	if isinstance(code, dict):
		code = next(iter(code.values()), None)
	elif isinstance(code, (list, tuple)):
		if len(code) != 1:
			return [], [wt._e("body_params", "param_count_mismatch", "An authentication template takes exactly one parameter: the code.")]
		code = code[0]
	text = str(code if code is not None else "").strip()
	if not text:
		return [], [wt._e("body_params", "empty_param", "The one-time code cannot be empty.")]
	if len(text) > wt.OTP_CODE_MAX or not re.fullmatch(r"[A-Za-z0-9]+", text):
		return [], [wt._e("body_params", "invalid_code", f"The code must be 1-{wt.OTP_CODE_MAX} letters or digits.")]
	return [
		{"type": "body", "parameters": [{"type": "text", "text": text}]},
		{"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": text}]},
	], []
