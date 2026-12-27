"""Scope and agent-restriction enforcement for the Huf public developer API (v1).

The critical rule for this platform: an API key can only ever REDUCE the
authority of the caller, never increase it. `huf.api.v1.auth._resolve_api_key`
resolves WHO is calling and attaches the key's `credential_scopes` /
`credential_agent_restriction` onto the `RequestContext`; this module
enforces WHAT that key is allowed to do, on top of (never instead of) the
normal Huf/Frappe capability and ownership checks each handler already
performs.

Session (and OAuth, once implemented) auth leaves `credential_scopes` /
`credential_agent_restriction` as `None` on the context - those requests
are unrestricted by credential scope, governed only by the underlying
capability/ownership checks, same as before this module existed.
"""

from huf.api.v1.context import RequestContext
from huf.api.v1.errors import AuthorizationError
from huf.api.v1.registry import derived_action_scopes

# Single source of truth for every scope an API key may carry. The first
# group is in use today; the second group is reserved up-front so later
# track-07 PRs only reference scopes rather than extend the catalogue.
ALLOWED_SCOPES = frozenset(
	[
		"agents:read",
		"agents:run",
		"conversations:read",
		"conversations:write",
		"files:read",
		"files:write",
		"voice:use",
		"ocr:use",
		"channels:reply",
		"channels:reset",
		"evals:run",
		# Reserved for upcoming v1 endpoints (T07 PR2-PR6, PR10+).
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
		"gateways:sandbox",
		"identity:read",
		"events:read",
		# Message templates of a gateway (routes come from the huf_api_v1_routes hook; channel-neutral names).
		"templates:read",
		"templates:write",
		"decisions:read",
		"decisions:run",
		"decisions:evaluate",
		"decisions:admin",
		# Page authoring over MCP (huf.ai.external.pages), on top of mcp:read.
		"pages:read",
		"pages:write",
		"pages:publish",
	]
)

# Endpoint action -> required scope, derived from the route registry so the
# two can never drift apart.
ACTION_SCOPES = derived_action_scopes()


def require_scope(context: RequestContext, scope: str) -> None:
	"""Raise `AuthorizationError` unless `context`'s credential permits `scope`.

	Session/OAuth auth (`context.credential_scopes is None`) is unrestricted
	by credential scope - normal capability checks elsewhere still apply.
	"""
	if context.credential_scopes is None:
		return

	if scope not in context.credential_scopes:
		raise AuthorizationError(f"This API key does not have the '{scope}' scope.")


def require_agent_allowed(context: RequestContext, agent_id: str) -> None:
	"""Raise `AuthorizationError` unless `context`'s credential permits `agent_id`.

	`context.credential_agent_restriction is None` means no restriction is
	in effect (session/OAuth auth). Mode "all" always passes; mode
	"selected" requires `agent_id` to be in the restricted agent list.
	"""
	restriction = context.credential_agent_restriction
	if restriction is None:
		return

	if restriction.get("mode") == "selected" and agent_id not in (restriction.get("agents") or []):
		raise AuthorizationError(f"This API key is not permitted to use agent '{agent_id}'.")
