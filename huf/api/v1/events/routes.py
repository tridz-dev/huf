"""Event feed and stream routes, appended to `registry.ROUTES`.

`/events/stream` and `/events/types` come before `/events/{event_id}` so they are not read as event ids.
"""


def _event_by_id(context, event_id):
	from huf.api.v1.events.handlers import handle_get_event

	return handle_get_event(context, event_id)


def build_event_routes(Route, _ep, _ep_no_params) -> tuple:
	return (
		Route(
			"GET", "/events", "listEvents",
			"List events after a cursor (message status, template status, flow steps, handoff, config); filter by type, bundles, gateways, flows (comma-separated; a flow may be a prefix ending in *)",
			"huf.api.v1.events.handlers:handle_list_events",
			scope="events:read", tags=("events",), query_params=("after", "types", "bundle", "gateway", "flow", "limit"),
			response_schema="EventList",
		),
		Route(
			"GET", "/events/stream", "streamEvents",
			"Server-Sent Events over the same filters; resume with Last-Event-ID or ?after=. Content type text/event-stream.",
			"huf.api.v1.events.handlers:handle_event_stream",
			scope="events:read", tags=("events",), query_params=("after", "types", "bundle", "gateway", "flow"),
			response_schema="EventList",
		),
		Route(
			"GET", "/events/types", "listEventTypes", "List the event types",
			"huf.api.v1.events.handlers:handle_event_types",
			scope="events:read", tags=("events",), response_schema="EventTypeList",
		),
		Route(
			"GET", "/events/{event_id}", "getEvent", "Get one event",
			_event_by_id,
			scope="events:read", tags=("events",), response_schema="Event",
		),
	)
