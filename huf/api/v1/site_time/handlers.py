"""GET /site/time: the site's time zone, readable by any authenticated caller (no scope, no System Settings access needed)."""

from __future__ import annotations

from huf.api.v1.site_time.zone import site_time
from huf.api.v1.context import RequestContext


def handle_site_time(context: RequestContext) -> dict:
	return site_time()
