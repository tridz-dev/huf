# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Pure helpers for the WhatsApp message log: cursors, limits, dates and previews."""

from __future__ import annotations

import base64
import json
import re
from datetime import timedelta
from typing import Any

import frappe

LOG_DEFAULT_LIMIT = 50
LOG_MAX_LIMIT = 100
LOG_PREVIEW_CHARS = 300
_TAG_RE = re.compile(r"<[^>]+>")


class LogError(Exception):
	def __init__(self, payload: dict[str, Any]):
		super().__init__(payload.get("error"))
		self.payload = payload


def log_limit(limit: Any) -> int:
	try:
		value = int(limit)
	except (TypeError, ValueError):
		value = LOG_DEFAULT_LIMIT
	return max(1, min(value, LOG_MAX_LIMIT))


def encode_cursor(creation: Any, name: str) -> str:
	raw = json.dumps({"c": iso(creation), "n": name}, separators=(",", ":"))
	return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[Any, str] | None:
	if not cursor:
		return None
	try:
		padded = str(cursor) + "=" * (-len(str(cursor)) % 4)
		data = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
		return frappe.utils.get_datetime(data["c"]), str(data["n"])
	except Exception:
		raise LogError(error_payload("invalid_cursor", "The cursor is not valid.")) from None


def iso(value: Any) -> str | None:
	if not value:
		return None
	try:
		return frappe.utils.get_datetime(value).isoformat()
	except Exception:
		return str(value)


def preview(text: Any) -> str:
	plain = _TAG_RE.sub("", str(text or "")).strip()
	return plain[:LOG_PREVIEW_CHARS]


def date_bounds(date_from: Any, date_to: Any) -> tuple[Any, Any]:
	"""(inclusive start, exclusive end); a date-only ``date_to`` includes that whole day."""
	try:
		start = frappe.utils.get_datetime(date_from) if date_from else None
		end = None
		if date_to:
			end = frappe.utils.get_datetime(date_to)
			if len(str(date_to).strip()) <= 10:
				end = end + timedelta(days=1)
			else:
				end = end + timedelta(microseconds=1)
	except Exception:
		raise LogError(error_payload("invalid_date", "date_from/date_to must be ISO dates or datetimes.")) from None
	return start, end


def like(value: str) -> str:
	return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def error_payload(code: str, message: str = "") -> dict[str, Any]:
	out: dict[str, Any] = {"success": False, "error": code}
	if message:
		out["message"] = message
	return out
