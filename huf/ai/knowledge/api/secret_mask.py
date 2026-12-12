"""Mask secrets stored in a Knowledge Source's ``advanced_config`` JSON.

The ``advanced_config`` column only ever holds the masked JSON, so no list, report, export or REST read can leak
a secret. The real values live in the encrypted password store (see ``KnowledgeSource``). Saving the
placeholder keeps the stored secret while saving any other value replaces it.
"""

from __future__ import annotations

import json
import re
from typing import Any

from huf.ai.knowledge.api.secret_nested import (
	extract_secrets,
	graft_secrets,
	has_placeholder,
	mask_nested,
	restore_placeholders,
)

PLACEHOLDER = "********"
_SECRET_KEY = re.compile(r"(api_?key|password|passwd|secret|token|credential|private_?key|auth)", re.I)
_URL_PASSWORD = re.compile(r"(://[^:/@\s]*:)([^@/\s]+)(@)")


def is_secret_key(key: str) -> bool:
	return bool(_SECRET_KEY.search(str(key)))


def _mask_value(key: str, value: Any) -> Any:
	if isinstance(value, (dict, list)):
		return mask_nested(key, value, _mask_value)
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
	out = restore_placeholders(new, old, PLACEHOLDER, _stored_secret)
	return out if isinstance(new_text, dict) else json.dumps(out)


def _stored_secret(stored: Any, placeholder_value: str) -> str:
	if placeholder_value == PLACEHOLDER:
		return stored if isinstance(stored, str) else str(stored)
	# URL with a masked password: take the password from the stored URL
	match = _URL_PASSWORD.search(str(stored))
	return match.group(2) if match else ""


SERVER_KEYS = {"host", "hostname", "url", "endpoint", "redis_url", "connection_string", "dsn", "uri"}
CHANGE_SERVER_MESSAGE = "Enter the API key again to change the server."


def is_server_key(key: str) -> bool:
	"""True for keys that name the server a secret is sent to."""
	return key in SERVER_KEYS or str(key).endswith(("_host", "_url", "_uri", "_endpoint", "_connection_string"))


def split_config(full_text: Any) -> tuple[Any, dict]:
	"""Split a plaintext config into ``(masked config, {key: real value})`` for every value masking changed."""
	data = _load(full_text)
	if data is None:
		return mask_config(full_text), {}
	secrets = {}
	for key, value in data.items():
		found = extract_secrets(key, value, _mask_value)
		if found is not None:
			secrets[key] = found
	return mask_config(full_text), secrets


def join_secrets(masked_text: Any, secrets: dict | None) -> Any:
	"""Inverse of ``split_config``: put the stored real values back into the masked config."""
	data = _load(masked_text)
	if data is None or not secrets:
		return masked_text
	out = {k: graft_secrets(v, secrets.get(k)) for k, v in data.items()}
	return out if isinstance(masked_text, dict) else json.dumps(out)


def server_change_keeps_secret(new_text: Any, old_full_text: Any, defaults: dict | None = None) -> bool:
	"""True if a server key changed while a secret in the new config is still the placeholder.

	That combination would send the stored secret to a server the editor typed in. A key missing from the
	old config counts as its schema default (the form fills defaults in), and blank equals missing.
	"""
	new, old = _load(new_text), {**(defaults or {}), **(_load(old_full_text) or {})}
	if not new:
		return False
	moved = any(
		is_server_key(k) and v.strip() != str(_mask_value(k, old.get(k)) or "").strip()
		for k, v in new.items()
		if isinstance(v, str)
	)
	kept = any(has_placeholder(v, PLACEHOLDER) for v in new.values())
	return moved and kept
