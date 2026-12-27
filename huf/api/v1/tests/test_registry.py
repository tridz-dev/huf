"""Registry <-> router parity, scope coverage and golden-route tests (bench-less)."""

import pytest

from huf.api.v1 import registry
from huf.api.v1.scopes import ACTION_SCOPES, ALLOWED_SCOPES

# Golden table captured from the pre-registry router (_STATIC_ENDPOINTS/_PATH_ENDPOINTS),
# as (path-as-requested, requires_auth). Any change here is a behaviour change.
GOLDEN_REQUESTS = [
	("ping", False),
	("me", True),
	("agents", True),
	("agents/abc", True),
	("conversations", True),
	("conversations/c1", True),
	("conversations/c1/messages", True),
	("responses", True),
	("runs/r1", True),
	("openapi.json", False),
]

# The pre-refactor ACTION_SCOPES, verbatim.
LEGACY_ACTION_SCOPES = {
	"agents:list": "agents:read",
	"agents:get": "agents:read",
	"conversations:list": "conversations:read",
	"conversations:create": "conversations:write",
	"conversations:get": "conversations:read",
	"conversations:messages": "conversations:read",
	"responses:create": "agents:run",
	"responses:stream": "agents:run",
	"runs:get": "conversations:read",
	"channels:reply": "channels:reply",
}

LEGACY_ALLOWED_SCOPES = {
	"agents:read",
	"agents:run",
	"conversations:read",
	"conversations:write",
	"files:read",
	"files:write",
	"voice:use",
	"ocr:use",
	"channels:reply",
}

NEW_SCOPES = {
	"channels:reset",
	"gateways:sandbox",
	"identity:read",
	"events:read",
	"templates:read",
	"templates:write",
	"evals:run",
	"runs:read",
	"runs:cancel",
	"knowledge:read",
	"knowledge:write",
	"tools:read",
	"skills:read",
	"flows:read",
	"flows:run",
	"procedures:read",
	"procedures:run",
	"providers:read",
	"approvals:read",
	"approvals:decide",
	"config:apply",
	"mcp:read",
	"gateways:read",
	"decisions:read",
	"decisions:run",
	"decisions:evaluate",
	"decisions:admin",
	"pages:read",
	"pages:write",
	"pages:publish",
}


@pytest.mark.parametrize(("path", "requires_auth"), GOLDEN_REQUESTS)
def test_golden_routes_resolve_with_expected_auth(path, requires_auth):
	matched = registry.match(path)
	assert matched is not None, path
	assert matched[0].requires_auth is requires_auth


def test_every_route_is_routable_and_handler_resolves():
	for route in registry.ROUTES:
		# Substitute each placeholder with a dummy value and require the route to be found.
		path = route.path.strip("/")
		for param in route.path_params:
			path = path.replace("{" + param + "}", "x1")
		matched = registry.match(path, route.method)
		assert matched is not None, route.path
		assert matched[0] is route, route.path
		assert set(matched[1]) == set(route.path_params)
		assert callable(route.resolve_handler()), route.path


def test_method_and_path_pairs_are_unique():
	pairs = [(r.method, r.path) for r in registry.ROUTES]
	assert len(pairs) == len(set(pairs))
	ops = [r.operation_id for r in registry.ROUTES]
	assert len(ops) == len(set(ops))


def test_every_authenticated_route_has_a_known_scope_or_is_exempt():
	for route in registry.ROUTES:
		if not route.requires_auth:
			assert route.scope is None, f"public route {route.path} must not declare a scope"
			continue
		if route.scope_exempt:
			assert route.scope is None
			continue
		assert route.scope in ALLOWED_SCOPES, f"{route.method} {route.path} lacks a valid scope"


def test_every_route_declares_a_response_schema():
	for route in registry.ROUTES:
		assert route.response_schema, f"{route.method} {route.path} has no response schema"


def test_scope_exemptions_are_only_identity_and_session_only_device_approval():
	# /me needs no scope; the device-approval routes are exempt because the
	# handlers reject every non-session credential (an API key can never mint a key).
	# /site/time returns only the site's time zone, its UTC offset and the clock (no records, nothing per user).
	exempt = {r.path for r in registry.ROUTES if r.scope_exempt}
	assert exempt == {"/me", "/auth/device/lookup", "/auth/device/approve", "/site/time"}


def test_path_params_bind_by_name():
	route, params = registry.match("conversations/c9/messages", "GET")
	assert route.operation_id == "listMessages"
	assert params == {"conversation_id": "c9"}


def test_more_specific_conversation_route_wins_over_detail():
	assert registry.match("conversations/c1")[0].operation_id == "getConversation"


def test_unknown_and_extra_segment_paths_do_not_match():
	assert registry.match("nope") is None
	assert registry.match("agents/a/b") is None
	assert registry.match("runs/a/b/c") is None
	assert registry.match("") is None


def test_method_selects_between_routes_on_one_path():
	assert registry.match("conversations", "GET")[0].operation_id == "listConversations"
	assert registry.match("conversations", "POST")[0].operation_id == "createConversation"


def test_unregistered_method_falls_back_to_path_match_like_legacy_router():
	# The legacy router dispatched on path alone; e.g. DELETE /agents still reached the handler.
	assert registry.match("agents", "DELETE")[0].operation_id == "listAgents"


def test_trailing_and_duplicate_slashes_are_tolerated():
	assert registry.match("agents/")[0].operation_id == "listAgents"
	assert registry.match("agents//abc")[0].operation_id == "getAgent"


def test_action_scopes_unchanged_from_legacy_table():
	# T07-PR2 intentionally adds the run lifecycle actions; every legacy pair is unchanged.
	assert {k: v for k, v in ACTION_SCOPES.items() if k in LEGACY_ACTION_SCOPES} == LEGACY_ACTION_SCOPES
	assert set(ACTION_SCOPES) - set(LEGACY_ACTION_SCOPES) == {"runs:list", "runs:events", "runs:cancel", "runs:resume"}


def test_allowed_scopes_superset_of_legacy_plus_new():
	assert LEGACY_ALLOWED_SCOPES <= ALLOWED_SCOPES
	assert NEW_SCOPES <= ALLOWED_SCOPES
	assert ALLOWED_SCOPES == LEGACY_ALLOWED_SCOPES | NEW_SCOPES


def test_action_scopes_values_are_allowed_scopes():
	assert set(ACTION_SCOPES.values()) <= ALLOWED_SCOPES


def test_api_key_doctype_reexports_single_source():
	from huf.huf.doctype.huf_api_key import huf_api_key

	assert huf_api_key.ALLOWED_SCOPES is ALLOWED_SCOPES
