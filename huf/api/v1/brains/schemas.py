"""OpenAPI schemas of the connector routes."""

_OBJECT = {"type": "object", "additionalProperties": True}

BRAIN_SCHEMAS: dict[str, dict] = {
	"BrainConnector": {"type": "object", "properties": {"online": {"type": "boolean"}, "brain": {"type": "string"}, "label": {"type": "string"}, "cli_version": {"type": "string"}, "connector_version": {"type": "string"}}, "additionalProperties": True},
	"BrainConnectRequest": {"type": "object", "required": ["brain", "auth_method"], "properties": {"brain": {"type": "string"}, "auth_method": {"type": "string"}, "label": {"type": "string"}, "cli_version": {"type": "string"}, "connector_version": {"type": "string"}}, "additionalProperties": True},
	"BrainConnection": {"type": "object", "properties": {"connector_id": {"type": "string"}, "user": {"type": "string"}, "max_wait_seconds": {"type": "integer"}}, "additionalProperties": True},
	"BrainClaimRequest": {"type": "object", "required": ["connector_id"], "properties": {"connector_id": {"type": "string"}, "wait": {"type": "number"}}, "additionalProperties": True},
	"BrainClaim": {"type": "object", "properties": {"turn": {"type": ["object", "null"], "additionalProperties": True}}, "additionalProperties": True},
	"BrainHeartbeatRequest": {"type": "object", "required": ["connector_id", "claim"], "properties": {"connector_id": {"type": "string"}, "claim": {"type": "string"}}, "additionalProperties": True},
	"BrainTurnState": {"type": "object", "properties": {"state": {"type": "string"}}, "additionalProperties": True},
	"BrainResultRequest": {"type": "object", "required": ["claim", "status"], "properties": {"claim": {"type": "string"}, "status": {"type": "string", "enum": ["success", "error"]}, "text": {"type": "string"}, "usage": _OBJECT, "error_code": {"type": "string"}, "error": {"type": "string"}}, "additionalProperties": True},
	"BrainResultOutcome": {"type": "object", "properties": {"outcome": {"type": "string", "enum": ["accepted", "duplicate", "cancelled", "late"]}}, "additionalProperties": True},
	"BrainDisconnectRequest": {"type": "object", "properties": {"connector_id": {"type": "string"}}, "additionalProperties": True},
	"BrainDisconnection": {"type": "object", "properties": {"disconnected": {"type": "boolean"}}, "additionalProperties": True},
}
