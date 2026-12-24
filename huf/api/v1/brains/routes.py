"""Route table of the connector API."""

from huf.api.v1.brains.schemas import BRAIN_SCHEMAS

_HANDLERS = "huf.api.v1.brains.endpoints"


def build_brain_routes(route_cls) -> tuple:
	return (
		route_cls(
			"GET", "/brains", "getBrainConnector", "The caller's own connector, if one is online",
			f"{_HANDLERS}:handle_status",
			scope="brains:connect", tags=("brains",), response_schema=BRAIN_SCHEMAS["BrainConnector"],
		),
		route_cls(
			"POST", "/brains/connect", "connectBrain", "Register the caller's computer as their connector",
			f"{_HANDLERS}:handle_connect",
			scope="brains:connect", tags=("brains",),
			request_schema=BRAIN_SCHEMAS["BrainConnectRequest"], response_schema=BRAIN_SCHEMAS["BrainConnection"],
		),
		route_cls(
			"POST", "/brains/claim", "claimBrainTurn", "Claim the caller's next queued turn (long poll)",
			f"{_HANDLERS}:handle_claim",
			scope="brains:connect", tags=("brains",),
			request_schema=BRAIN_SCHEMAS["BrainClaimRequest"], response_schema=BRAIN_SCHEMAS["BrainClaim"],
		),
		route_cls(
			"POST", "/brains/turns/{turn_id}/heartbeat", "beatBrainTurn", "Keep a claimed turn alive and read its state",
			f"{_HANDLERS}:handle_heartbeat",
			scope="brains:connect", tags=("brains",),
			request_schema=BRAIN_SCHEMAS["BrainHeartbeatRequest"], response_schema=BRAIN_SCHEMAS["BrainTurnState"],
		),
		route_cls(
			"POST", "/brains/turns/{turn_id}/result", "finishBrainTurn", "Return the answer of a claimed turn",
			f"{_HANDLERS}:handle_result",
			scope="brains:connect", tags=("brains",),
			request_schema=BRAIN_SCHEMAS["BrainResultRequest"], response_schema=BRAIN_SCHEMAS["BrainResultOutcome"],
		),
		route_cls(
			"POST", "/brains/disconnect", "disconnectBrain", "Stop the caller's connector",
			f"{_HANDLERS}:handle_disconnect",
			scope="brains:connect", tags=("brains",),
			request_schema=BRAIN_SCHEMAS["BrainDisconnectRequest"], response_schema=BRAIN_SCHEMAS["BrainDisconnection"],
		),
	)
