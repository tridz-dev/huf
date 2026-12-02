"""Mask secrets stored in a Knowledge Source's ``advanced_config`` JSON.

Stored values stay plaintext (backends read them). API responses carry ``PLACEHOLDER`` instead, and saving
the placeholder keeps the stored secret while saving any other value replaces it.
"""

from __future__ import annotations

import json
import re
from typing import Any

PLACEHOLDER = "********"
_SECRET_KEY = re.compile(r"(api_?key|password|passwd|secret|token|credential|private_?key|auth)", re.I)
_URL_PASSWORD = re.compile(r"(://[^:/@\s]*:)([^@/\s]+)(@)")


def is_secret_key(key: str) -> bool:
	return bool(_SECRET_KEY.search(str(key)))


def _mask_value(key: str, value: Any) -> Any:
	if isinstance(value, str) and value:
		if is_secret_key(key):
			return PLACEHOLDER
		return _URL_PASSWORD.sub(r"\1" + PLACEHOLDER + r"\3", value)
	return value


def _load(text: Any) -> dict | None:
	if isinstance(text, dict):
		return text
	try:
		data = json.loads(text) if isinstance(text, str) and text.strip() else None
	except ValueError:
		return None
	return data if isinstance(data, dict) else None


def mask_config(text: Any) -> Any:
	"""Return the config with secret values replaced (same type as the input). Unparseable text is blanked if it holds secrets."""
	data = _load(text)
	if data is None:
		if isinstance(text, str) and text.strip() and _SECRET_KEY.search(text):
			return "{}"
		return text
	masked = {k: _mask_value(k, v) for k, v in data.items()}
	return masked if isinstance(text, dict) else json.dumps(masked)


def merge_placeholders(new_text: Any, old_text: Any) -> Any:
	"""Put the stored secret back wherever ``new_text`` still holds the placeholder; drop it if nothing is stored."""
	new = _load(new_text)
	if new is None:
		return new_text
	old = _load(old_text) or {}
	out = {}
	for key, value in new.items():
		if isinstance(value, str) and PLACEHOLDER in value:
			stored = old.get(key)
			if stored is None or stored == "":
				continue
			value = value.replace(PLACEHOLDER, _stored_secret(stored, value))
		out[key] = value
	return out if isinstance(new_text, dict) else json.dumps(out)


def _stored_secret(stored: Any, placeholder_value: str) -> str:
	if placeholder_value == PLACEHOLDER:
		return stored if isinstance(stored, str) else str(stored)
	# URL with a masked password: take the password from the stored URL
	match = _URL_PASSWORD.search(str(stored))
	return match.group(2) if match else ""
