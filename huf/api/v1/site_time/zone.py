# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The site's time zone, for clients that read Frappe's naive local datetimes (stored in the zone of System Settings)."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from frappe.utils import get_system_timezone


def zone() -> ZoneInfo:
	try:
		return ZoneInfo(get_system_timezone())
	except ZoneInfoNotFoundError:
		return ZoneInfo("UTC")


def to_utc_iso(value) -> str | None:
	"""A naive site-local datetime (or its string) as an ISO 8601 UTC string ending in ``Z``; None for an empty value."""
	if not value:
		return None
	moment = frappe.utils.get_datetime(value)
	if moment.tzinfo is None:
		moment = moment.replace(tzinfo=zone())
	return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def site_time() -> dict:
	"""``{time_zone, utc_offset_minutes, now}``: the zone name, its offset right now, and the current time as ISO UTC."""
	now = datetime.now(UTC)
	local = now.astimezone(zone())
	return {
		"time_zone": str(zone()),
		"utc_offset_minutes": int(local.utcoffset().total_seconds() // 60),
		"now": now.isoformat().replace("+00:00", "Z"),
	}
