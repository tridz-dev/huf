"""Short, credential-free summaries of provider error responses.

A 4xx body usually says exactly what is wrong (unknown model, bad field). The summary keeps
the HTTP status and a truncated provider message so a failed run can be diagnosed; it never
carries request or response headers and masks anything that looks like a key or token.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

MAX_SUMMARY_CHARS = 200
MAX_BODY_BYTES = 4096
_CREDENTIAL = re.compile(
	r"(?i)(bearer\s+[A-Za-z0-9._~+/=-]+|\b(?:sk|pk|key|tok|token)[-_][A-Za-z0-9._-]{6,}|\b[A-Za-z0-9_-]{32,}\b)"
)
_SECRET_HEADER = re.compile(r"(?i)key|secret|token|password|authorization")


def _provider_message(raw: bytes) -> str:
	text = raw[:MAX_BODY_BYTES].decode("utf-8", errors="replace")
	try:
		body: Any = json.loads(text)
	except ValueError:
		return text
	if isinstance(body, Mapping):
		error = body.get("error")
		for candidate in (
			error.get("message") if isinstance(error, Mapping) else error,
			body.get("message"),
			body.get("detail"),
		):
			if isinstance(candidate, str) and candidate.strip():
				return candidate
	return ""


def summarize_http_error(status: int, raw: bytes, headers: Mapping[str, str] | None = None) -> str:
	"""``"HTTP 400: <provider message>"`` truncated to ``MAX_SUMMARY_CHARS``, credentials masked.

	``headers`` are the request headers; the values of credential-bearing ones are removed from
	the message even when the provider echoes them back.
	"""
	message = " ".join(_provider_message(raw or b"").split())
	for name, value in (headers or {}).items():
		if _SECRET_HEADER.search(name) and isinstance(value, str) and value:
			for secret in {value, value.split(" ", 1)[-1]}:
				if len(secret) >= 4:
					message = message.replace(secret, "[redacted]")
	message = _CREDENTIAL.sub("[redacted]", message)
	summary = f"HTTP {int(status)}: {message}" if message else f"HTTP {int(status)}"
	return summary[:MAX_SUMMARY_CHARS]
