"""Redaction of span attributes (single module; every span write goes through ``redact_attrs``).

Default policy: never store content. Prompt text, tool args/results, response bodies, queries and
commands are replaced by their length and a short hash. Secrets are always dropped, even when content
capture is on. ``capture_content`` (``Agent Settings.otel_capture_content``) keeps content keys, but
truncated, and still drops secrets.
"""

from __future__ import annotations

import hashlib
import re

MAX_STR = 256
MAX_CONTENT_STR = 2000
MAX_LIST = 20
MAX_DEPTH = 3

CONTENT_KEYS = frozenset(
	{
		"prompt", "messages", "message", "query", "command", "args", "arguments", "tool_args",
		"result", "tool_result", "response", "output", "input", "content", "text", "body",
		"stdout", "stderr", "completion", "system_prompt",
	}
)
SECRET_RE = re.compile(
	r"(pass(word)?|secret|token(?!s)|api[_-]?key|authorization|bearer|credential|cookie|private[_-]?key|headers?)",
	re.IGNORECASE,
)
# Token *counts* are metrics, not secrets.
SAFE_TOKEN_KEYS = re.compile(r"(^|_)tokens?($|_)", re.IGNORECASE)
_SECRET_VALUE_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,}|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+)")


def content_hash(value) -> str:
	return hashlib.sha256(str(value).encode("utf-8", "replace")).hexdigest()[:16]


def is_secret_key(key: str) -> bool:
	key = str(key)
	if SAFE_TOKEN_KEYS.search(key) and not re.search(r"(api[_-]?key|secret|pass)", key, re.IGNORECASE):
		return False
	return bool(SECRET_RE.search(key))


def redact_attrs(attrs: dict | None, capture_content: bool = False) -> dict:
	"""Return a JSON-safe, redacted copy of ``attrs``. Never raises."""
	try:
		return _redact_dict(attrs or {}, capture_content, 0)
	except Exception:  # noqa: BLE001 - redaction failure must drop data, not leak it
		return {"redaction_error": True}


def _redact_dict(data: dict, capture: bool, depth: int) -> dict:
	out: dict = {}
	for key, value in data.items():
		key = str(key)
		if is_secret_key(key):
			continue
		if key.lower() in CONTENT_KEYS:
			if capture:
				out[key] = _clean(value, capture, depth + 1, MAX_CONTENT_STR)
			else:
				text = value if isinstance(value, str) else repr(value)
				out[f"{key}_len"] = len(text)
				out[f"{key}_hash"] = content_hash(text)
			continue
		out[key] = _clean(value, capture, depth + 1, MAX_STR)
	return out


def _clean(value, capture: bool, depth: int, max_str: int):
	if value is None or isinstance(value, (bool, int, float)):
		return value
	if isinstance(value, str):
		if _SECRET_VALUE_RE.search(value):
			return "[redacted]"
		return value if len(value) <= max_str else value[:max_str] + "..."
	if depth >= MAX_DEPTH:
		return "[truncated]"
	if isinstance(value, dict):
		return _redact_dict(value, capture, depth)
	if isinstance(value, (list, tuple, set)):
		return [_clean(v, capture, depth + 1, max_str) for v in list(value)[:MAX_LIST]]
	return str(type(value).__name__)
