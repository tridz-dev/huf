"""Channel session routes, appended to `registry.ROUTES`."""

RESET_REQUEST = {
	"type": "object",
	"properties": {
		"conversation": {"type": "string", "enum": ["reset", "close", "keep"], "description": "What to do with the contact's conversation row: clear its 24h window (default), close it, or leave it."},
		"state_keys": {"type": "array", "items": {"type": "string"}, "description": "Exact Flow State keys to delete instead of every key that contains the contact id."},
		"tables": {"type": "array", "items": {"type": "object", "properties": {"table": {"type": "string"}, "field": {"type": "string"}}, "required": ["table", "field"]}, "description": "Data Table rows to delete where the field equals the contact id."},
		"allow_live": {"type": "boolean", "description": "Required to reset a contact on a gateway that is not a sandbox gateway."},
	},
}

RESET_RESPONSE = {
	"type": "object",
	"properties": {
		"gateway": {"type": "string"},
		"contact": {"type": "string"},
		"flows": {"type": "array", "items": {"type": "string"}},
		"members_removed": {"type": "integer"},
		"flow_state_removed": {"type": "integer"},
		"conversations": {"type": "integer"},
		"table_rows_removed": {"type": "object", "additionalProperties": {"type": "integer"}},
	},
}

CLOCK_REQUEST = {
	"type": "object",
	"required": ["seconds"],
	"properties": {
		"seconds": {"type": "integer", "minimum": 1, "description": "How far to move the gateway's clock forward (at most 90 days)."},
		"wake": {"type": "boolean", "description": "Wake the waits that are now due at once (default true) instead of at the next scheduler tick."},
	},
}

CLOCK_RESPONSE = {
	"type": "object",
	"properties": {
		"gateway": {"type": "string"},
		"advanced_seconds": {"type": "integer"},
		"waiting_runs": {"type": "integer"},
		"conversations": {"type": "integer"},
		"saved_data_rows": {"type": "integer"},
		"woken": {"type": "array", "items": {"type": "string"}, "description": "Flow runs woken by this call."},
	},
}


def build_channel_routes(Route, _ep, _ep_no_params) -> tuple:
	return (
		Route(
			"POST", "/gateways/{gateway}/contacts/{contact}/reset", "resetGatewayContact",
			"Forget one customer's session on a gateway: cancel their runs, clear their saved flow data and 24h window, optionally delete test rows",
			"huf.api.v1.channel_session.handlers:handle_reset_contact",
			scope="channels:reset", tags=("gateways",), request_schema=RESET_REQUEST, response_schema=RESET_RESPONSE,
		),
		Route(
			"POST", "/gateways/{gateway}/clock/advance", "advanceGatewayClock",
			"Sandbox gateways only: fast-forward waits, the 24h window and saved-data expiry by N seconds",
			"huf.api.v1.channel_session.handlers:handle_advance_clock",
			scope="gateways:sandbox", tags=("gateways",), request_schema=CLOCK_REQUEST, response_schema=CLOCK_RESPONSE,
		),
	)
