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


def build_channel_routes(Route, _ep, _ep_no_params) -> tuple:
	return (
		Route(
			"POST", "/gateways/{gateway}/contacts/{contact}/reset", "resetGatewayContact",
			"Forget one customer's session on a gateway: cancel their runs, clear their saved flow data and 24h window, optionally delete test rows",
			"huf.api.v1.channel_session.handlers:handle_reset_contact",
			scope="channels:reset", tags=("gateways",), request_schema=RESET_REQUEST, response_schema=RESET_RESPONSE,
		),
	)
