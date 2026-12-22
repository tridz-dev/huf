# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Template performance from Meta: sent, delivered, read and button clicks per template (``GET /{waba}/template_analytics``).

Read only. Meta answers per template id and day; :func:`aggregate` sums the days into one row per template. Meta takes at most
10 template ids per call (verified: https://developers.facebook.com/docs/whatsapp/business-management-api/analytics#template-analytics),
so :func:`fetch` batches. Template analytics must be switched on for the WABA once (``is_enabled_for_insights``); until then Meta
refuses and the caller gets ``analytics_not_enabled``.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable
from urllib.parse import urlparse

MAX_IDS_PER_CALL = 10
MAX_DAYS = 90
MAX_PAGES = 20  # per batch of template ids; Meta's answer is one page per 10 ids and 90 days, so this is generous
METRICS = ("SENT", "DELIVERED", "READ", "CLICKED")


def aggregate(pages: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
	"""{template_id: {sent, delivered, read, clicked, clicks: [{type, button_content, count}]}} summed over every data point."""
	out: dict[str, dict[str, Any]] = {}
	for page in pages:
		for series in page.get("data") or []:
			for point in series.get("data_points") or []:
				tid = str(point.get("template_id") or "")
				if not tid:
					continue
				row = out.setdefault(tid, {"sent": 0, "delivered": 0, "read": 0, "clicked": 0, "clicks": {}})
				for key in ("sent", "delivered", "read"):
					row[key] += int(point.get(key) or 0)
				for click in point.get("clicked") or []:
					label = (str(click.get("type") or ""), str(click.get("button_content") or ""))
					row["clicks"][label] = row["clicks"].get(label, 0) + int(click.get("count") or 0)
					row["clicked"] += int(click.get("count") or 0)
	for row in out.values():
		row["clicks"] = [{"type": t, "button_content": b, "count": n} for (t, b), n in sorted(row["clicks"].items())]
	return out


def _same_host(base: str, other: str) -> bool:
	"""True when ``other`` is an https (or same scheme as ``base``) URL on exactly the host and port of ``base``."""
	try:
		a, b = urlparse(base), urlparse(other)
		return bool(b.hostname) and b.scheme == a.scheme and b.hostname.lower() == (a.hostname or "").lower() and b.port == a.port
	except ValueError:
		return False


def fetch(acct: dict[str, Any], template_ids: list[str], days: int, http_get: Callable[..., Any], timeout: int = 15, now: float | None = None, report: dict[str, Any] | None = None) -> list[dict[str, Any]]:
	"""Raw Meta pages for ``template_ids`` over the last ``days`` days (raises on an HTTP error; the caller maps it).

	When ``report`` is given, ``report["partial"]`` is set True if any batch stopped before its last page
	(the ``MAX_PAGES`` cap or an off-host next link), so the caller can tell the totals are incomplete."""
	end = int(now if now is not None else time.time())
	start = end - max(1, min(int(days or 30), MAX_DAYS)) * 86400
	url = f"{acct['url']}/{acct['version']}/{acct['business_id']}/template_analytics"
	headers = {"Authorization": f"Bearer {acct['token']}"}
	pages = []
	ids = [str(t) for t in template_ids if t]
	for i in range(0, len(ids), MAX_IDS_PER_CALL):
		params = {"start": start, "end": end, "granularity": "DAILY", "metric_types": json.dumps(list(METRICS)),
			"template_ids": json.dumps(ids[i : i + MAX_IDS_PER_CALL])}
		next_url: str | None = url
		fetched = 0
		while next_url and fetched < MAX_PAGES:
			resp = http_get(next_url, headers=headers, params=params, timeout=timeout)
			resp.raise_for_status()
			data = resp.json()
			pages.append(data)
			fetched += 1
			next_url = ((data.get("paging") or {}).get("next")) or None
			if next_url and not _same_host(url, next_url):
				if report is not None:
					report["partial"] = True
				break  # never send the Bearer token to a host other than the one we called
			params = None  # the next link carries its own query
		if next_url and fetched >= MAX_PAGES and report is not None:
			report["partial"] = True
	return pages
