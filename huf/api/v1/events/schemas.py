"""OpenAPI component schemas for the event feed."""

EVENT_SCHEMAS: dict[str, dict] = {
	"Event": {
		"type": "object",
		"description": "A thin event: what happened and to what. Fetch the subject for the rest. Never carries message bodies.",
		"properties": {
			"id": {"type": "string", "description": "Increasing id; the cursor for `after` and `Last-Event-ID`."},
			"type": {"type": "string"},
			"occurred_at": {"type": ["string", "null"]},
			"subject": {"type": "object", "properties": {"kind": {"type": "string"}, "name": {"type": "string"}}},
			"bundle": {"type": ["string", "null"]},
			"gateway": {"type": ["string", "null"]},
			"flow": {"type": ["string", "null"]},
			"correlation": {"type": "object", "properties": {"run_id": {"type": ["string", "null"]}, "operation_id": {"type": ["string", "null"]}}},
			"data": {"type": "object", "additionalProperties": True},
		},
	},
	"EventList": {
		"type": "object",
		"properties": {
			"items": {"type": "array", "items": {"$ref": "#/components/schemas/Event"}},
			"last_event_id": {"type": ["string", "null"], "description": "Highest id scanned, also past events the caller may not see. Send it as `after`."},
			"has_more": {"type": "boolean"},
		},
	},
	"EventTypeList": {
		"type": "object",
		"properties": {"types": {"type": "array", "items": {"type": "object", "properties": {"type": {"type": "string"}, "description": {"type": "string"}}}}},
	},
}
