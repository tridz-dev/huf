"""Site time route, appended to `registry.ROUTES`."""

SITE_TIME_RESPONSE = {
	"type": "object",
	"properties": {
		"time_zone": {"type": "string", "description": "IANA zone of the site (System Settings); Frappe datetimes without an offset are in this zone."},
		"utc_offset_minutes": {"type": "integer", "description": "The zone's offset from UTC right now, in minutes."},
		"now": {"type": "string", "description": "The current time, ISO 8601 UTC."},
	},
}


def build_site_time_routes(Route, _ep, _ep_no_params) -> tuple:
	return (
		Route(
			"GET", "/site/time", "getSiteTime",
			"The site's time zone and offset: Huf and Frappe return datetimes without an offset, in this zone",
			"huf.api.v1.site_time.handlers:handle_site_time",
			scope_exempt=True, tags=("system",), response_schema=SITE_TIME_RESPONSE,
		),
	)
