"""Timezone-correct datetime formatting shared by the Decision REST and Desk read APIs."""

from __future__ import annotations

from typing import Any

import frappe


def _site_tzinfo():
	import datetime as _dt
	from zoneinfo import ZoneInfo

	try:
		from frappe.utils import get_system_timezone

		return ZoneInfo(str(get_system_timezone() or "UTC"))
	except Exception:
		return _dt.timezone.utc


def to_utc_iso(value: Any) -> str | None:
	"""ISO-8601 UTC string (``+00:00``) for a datetime or datetime string; None when empty.

	Frappe stores naive datetimes in the site time zone (System Settings), so a naive value is
	read as site-local wall-clock time and converted; aware values are converted as is.
	"""
	import datetime as _dt

	if value in (None, ""):
		return None
	if isinstance(value, str):
		from frappe.utils import get_datetime

		try:
			value = get_datetime(value)
		except Exception:
			return value
	if isinstance(value, _dt.date) and not isinstance(value, _dt.datetime):
		value = _dt.datetime.combine(value, _dt.time())
	if value.tzinfo is None:
		value = value.replace(tzinfo=_site_tzinfo())
	return value.astimezone(_dt.timezone.utc).isoformat()


_DATETIME_KEYS = ("creation", "modified", "started_at", "ended_at", "published_at", "finished_at", "last_healthcheck")


def normalize_datetimes(row: dict) -> dict:
	"""Convert the known datetime keys of ``row`` (in place) to UTC ISO-8601 strings."""
	for key in _DATETIME_KEYS:
		if key in row:
			row[key] = to_utc_iso(row[key])
	return row


def derive_ended_at(started_at: Any, latency_ms: Any, ended_at: Any = None):
	"""``ended_at`` when stored, else ``started_at + latency_ms`` (naive/aware as given), else None."""
	import datetime as _dt

	if ended_at:
		return ended_at
	if not started_at or not isinstance(latency_ms, (int, float)):
		return None
	if isinstance(started_at, str):
		from frappe.utils import get_datetime

		started_at = get_datetime(started_at)
	return started_at + _dt.timedelta(milliseconds=latency_ms)
