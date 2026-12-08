"""Consistent Decision Policy Version numbering and site-time `published_at`.

Older code numbered the first published version v0 and wrote ``published_at`` in UTC while every
other Frappe datetime (including ``creation``) is in the site time zone, so old rows read hours
off ("7 hours ago" for a row 1.5 hours old).

1. Policies that still hold a version_number 0 are renumbered up by one (highest first, so the
   unique numbers never collide). ``name`` and ``version_key`` stay as they are: other documents
   link to them.
2. ``published_at`` is moved from UTC to the site zone only on rows where it matches ``creation``
   shifted by the zone offset (never on rows already in site time), so a second run changes nothing.

Data-only, idempotent, no network access.
"""

from __future__ import annotations

from datetime import timedelta

import frappe
from frappe.utils import get_datetime, get_system_timezone

DOCTYPE = "Decision Policy Version"
TOLERANCE = timedelta(minutes=10)


def utc_to_site(value, tz_name: str):
	"""Naive UTC datetime -> naive datetime in ``tz_name``."""
	from zoneinfo import ZoneInfo
	from datetime import timezone

	return get_datetime(value).replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz_name)).replace(tzinfo=None)


def looks_like_utc(published_at, creation, tz_name: str) -> bool:
	"""True when ``published_at`` is the UTC reading of a moment close to ``creation`` (site time)."""
	if not published_at or not creation or tz_name in ("UTC", "Etc/UTC"):
		return False
	published, created = get_datetime(published_at), get_datetime(creation)
	if abs(published - created) <= TOLERANCE:
		return False  # already site time
	return abs(utc_to_site(published, tz_name) - created) <= TOLERANCE


def execute():
	if not frappe.db.exists("DocType", DOCTYPE) or not frappe.db.has_column(DOCTYPE, "version_number"):
		return

	for policy in frappe.get_all(DOCTYPE, filters={"version_number": 0}, pluck="policy"):
		rows = frappe.get_all(
			DOCTYPE, filters={"policy": policy}, fields=["name", "version_number"], order_by="version_number desc"
		)
		for row in rows:
			frappe.db.set_value(DOCTYPE, row.name, "version_number", row.version_number + 1, update_modified=False)

	tz_name = get_system_timezone()
	for row in frappe.get_all(DOCTYPE, fields=["name", "published_at", "creation"], filters={"published_at": ["is", "set"]}):
		if looks_like_utc(row.published_at, row.creation, tz_name):
			frappe.db.set_value(
				DOCTYPE, row.name, "published_at", utc_to_site(row.published_at, tz_name), update_modified=False
			)
