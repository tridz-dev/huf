"""Principal resolution for the Huf public developer API (v1).

`resolve_principal` is the single call site handlers rely on. Internally
it tries a chain of resolver functions, first match wins, so API-key and
OAuth support can be added later without changing the call site.
"""

from typing import Callable, Optional

import frappe

from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import AuthenticationError, AuthorizationError


def _resolve_session(request) -> Optional[RequestContext]:
	"""Resolve the principal from the current Frappe session cookie.

	Returns `None` (falls through to the next resolver) when there is no
	logged-in session; the caller is responsible for raising when no
	resolver in the chain finds a principal.
	"""
	user = frappe.session.user
	if not user or user == "Guest":
		return None
	return RequestContext(user=user, auth_mode=AuthMode.SESSION)


def _resolve_api_key(request) -> Optional[RequestContext]:
	"""Resolve the principal from an `X-Huf-Api-Key: <key>` header.

	Deliberately NOT `Authorization: Bearer ...`: Frappe's own
	`frappe.auth.validate_auth()` inspects any two-part `Authorization`
	header itself before our page_renderer ever runs, and hard-fails
	("Session Expired") if it doesn't parse as Frappe's own OAuth/API-key
	scheme (`token <key>:<secret>`). Confirmed live: a bearer-token
	credential in `Authorization` never reaches this resolver at all. A
	dedicated header sidesteps that collision entirely.

	Looks up and verifies the raw key against `Huf API Key` records (hash
	comparison only, never plaintext). Returns `None` (falls through to the
	next resolver) when there is no key header or the key does not verify,
	so a request with no API key still falls through to session auth
	instead of failing outright.

	Note: this resolves *identity* and attaches the key's `scopes` /
	`agent_restriction_mode` onto the returned context (as
	`credential_scopes` / `credential_agent_restriction`). Enforcing those
	restrictions against a specific request is handled by
	`huf.api.v1.scopes.require_scope` / `require_agent_allowed`, called
	from each endpoint handler - this resolver only carries the data.
	"""
	headers = getattr(request, "headers", None)
	if headers is None:
		headers = frappe.request.headers if frappe.request else {}

	raw_key = (headers.get("X-Huf-Api-Key") if headers else None) or ""
	raw_key = raw_key.strip()
	if not raw_key:
		return None

	from huf.huf.doctype.huf_api_key.huf_api_key import verify_key

	key_doc = verify_key(raw_key)
	if key_doc is None:
		return None

	return RequestContext(
		user=key_doc.owner,
		auth_mode=AuthMode.API_KEY,
		credential_scopes=key_doc._get_scopes_list(),
		credential_id=key_doc.name,
		credential_rate_limit=getattr(key_doc, "rate_limit_per_minute", None),
		credential_agent_restriction={
			"mode": key_doc.agent_restriction_mode,
			"agents": key_doc._get_restricted_agents_list(),
		},
	)


OAUTH_HEADER = "X-Huf-Authorization"


def _oauth_credential_scopes(token_scopes: str | None) -> list[str] | None:
	"""Map a Frappe OAuth token's scope string onto Huf credential scopes.

	A token carrying Frappe's catch-all `all` scope acts with the user's own
	authority (`None` = unrestricted, same as a session). Any other token is
	REDUCED to the Huf scopes it explicitly lists (possibly none), never widened.
	"""
	from huf.api.v1.scopes import ALLOWED_SCOPES

	tokens = set((token_scopes or "").replace(",", " ").split())
	if "all" in tokens:
		return None
	return sorted(tokens & ALLOWED_SCOPES)


def _resolve_oauth(request) -> Optional[RequestContext]:
	"""Resolve the principal from `X-Huf-Authorization: Bearer <frappe oauth token>`.

	A dedicated header (not `Authorization`) for the same reason as
	`X-Huf-Api-Key`: Frappe parses `Authorization` itself before the router
	runs. The token is validated against Frappe's `OAuth Bearer Token`
	(status Active, not expired). Returns `None` when the header is absent or
	the token does not verify, so the chain falls through.
	"""
	headers = getattr(request, "headers", None)
	if headers is None:
		headers = frappe.request.headers if frappe.request else {}

	raw = ((headers.get(OAUTH_HEADER) if headers else None) or "").strip()
	scheme, _, token = raw.partition(" ")
	token = token.strip()
	if scheme.lower() != "bearer" or not token:
		return None

	return _context_for_oauth_token(token)


def _stored_access_token(token: str) -> str:
	"""The value Frappe keeps in `OAuth Bearer Token.access_token` for this token.

	Frappe v16+ stores a hash (its upgrade patch also hashes older rows). There the raw
	value must never be looked up: a hash read from the database would work as a token.
	Older versions store the token itself.
	"""
	try:
		from frappe.integrations.doctype.oauth_bearer_token.oauth_bearer_token import get_oauth_token_hash
	except ImportError:
		return token
	return get_oauth_token_hash(token)


def _context_for_oauth_token(token: str) -> Optional[RequestContext]:
	"""The principal of an active, unexpired token of an enabled user, or `None`."""
	row = frappe.db.get_value(
		"OAuth Bearer Token",
		{"access_token": _stored_access_token(token)},
		["name", "user", "scopes", "status", "expiration_time"],
		as_dict=True,
	)
	if not row or row.status != "Active" or not row.user:
		return None
	if row.expiration_time and frappe.utils.now_datetime() > frappe.utils.get_datetime(row.expiration_time):
		return None
	if not frappe.db.get_value("User", row.user, "enabled"):
		return None

	return RequestContext(
		user=row.user,
		auth_mode=AuthMode.OAUTH,
		credential_scopes=_oauth_credential_scopes(row.scopes),
		credential_id=row.name,
	)


# Chain of resolvers tried in order; first non-None result wins.
_RESOLVER_CHAIN: list[Callable] = [
	_resolve_api_key,
	_resolve_oauth,
	_resolve_session,
]


def resolve_principal(request=None) -> RequestContext:
	"""Resolve the authenticated principal for the current request.

	Raises `AuthenticationError` if no resolver in the chain matches
	(e.g. an unauthenticated Guest session with no API key or OAuth
	token present).
	"""
	for resolver in _RESOLVER_CHAIN:
		context = resolver(request)
		if context is not None:
			return context

	raise AuthenticationError()


def _bearer_token(request, header: str) -> Optional[str]:
	"""The bearer token in `header`: `None` when there is no bearer scheme, `""` when it is empty."""
	scheme, _, token = (request.headers.get(header) or "").strip().partition(" ")
	return token.strip() if scheme.lower() == "bearer" else None


def resolve_mcp_principal(request) -> RequestContext:
	"""The principal for `/huf/api/v1/mcp`, refused when its user's roles do not allow MCP."""
	from huf.ai.external.access import REFUSED, may_use_mcp

	context = _mcp_principal(request)
	if not may_use_mcp(context.user):
		raise AuthorizationError(REFUSED)
	return context


def _mcp_principal(request) -> RequestContext:
	"""Resolve the principal for `/huf/api/v1/mcp`, the endpoint external MCP clients sign in to.

	Differs from `resolve_principal` for OAuth only:

	- the standard `Authorization: Bearer <token>` header works as well as `X-Huf-Authorization`;
	- a request that carries a bearer token stands or falls with it, never with a cookie session;
	- a token with the catch-all `all` scope is refused, and any other token is limited to the
	  scopes in this endpoint's metadata.
	"""
	from huf.ai.external.oauth import API_SCOPES, set_insufficient_scope_challenge

	context = _resolve_api_key(request)
	if context is not None:
		return context

	token = _bearer_token(request, OAUTH_HEADER)
	standard_header = token is None
	if standard_header:
		token = _bearer_token(request, "Authorization")
	if token is None:
		context = _resolve_session(request)
		if context is None:
			raise AuthenticationError()
		return context

	context = _context_for_oauth_token(token) if token else None
	# Frappe has already checked an `Authorization` token and switched to its user. If it did not,
	# it refused the token (for example the client lost a scope) and left a cookie user in place.
	if context is None or (standard_header and frappe.session.user != context.user):
		raise AuthenticationError("The access token is invalid, expired or revoked.")
	if context.credential_scopes is None:
		set_insufficient_scope_challenge()
		raise AuthorizationError(
			"Tokens with the 'all' scope are not accepted here. Sign in again and request only: "
			+ " ".join(API_SCOPES)
		)
	context.credential_scopes = [scope for scope in context.credential_scopes if scope in API_SCOPES]
	return context
