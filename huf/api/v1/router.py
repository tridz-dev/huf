"""Page renderer / router for the Huf public developer API (v1).

Follows the same `BaseRenderer` pattern as `huf.ai.agent.stream_renderer
.AgentStreamRenderer` so it plugs into Frappe's website routing via the
`page_renderer` hook, rather than `frappe.whitelist`. This keeps the API
on a clean `/huf/api/v1/<endpoint>` path (no `/api/method/...` prefix)
and gives Phase 2+ endpoints a single dispatch point to add to.

Routes are declared in `huf.api.v1.registry.ROUTES` (path template, method,
scope, handler); this module only dispatches. The renderer resolves the principal, builds
the `RequestContext`, calls the matched handler, and wraps the result
(or any `ApiError`) in the standard response envelope.
"""

import hmac
import json

import frappe
from frappe.website.page_renderers.base_renderer import BaseRenderer

from huf.ai.agent.key_restriction import request_restriction
from huf.api.v1 import registry
from huf.api.v1.auth import resolve_mcp_principal, resolve_principal
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import ApiError, AuthorizationError, NotFoundError, RateLimitError, ValidationError, error_response
from huf.api.v1.responses import success_response, take_response_headers, version_headers

ROUTE_PREFIX = "huf/api/v1/"

# Rate limits. Authenticated API-key requests are limited per key
# (`Huf API Key.rate_limit_per_minute`, default below); unauthenticated routes
# are limited per client IP. Session-authenticated requests are not limited here.
DEFAULT_KEY_RATE_LIMIT_PER_MINUTE = 120
UNAUTHENTICATED_IP_RATE_LIMIT_PER_MINUTE = 60
RATE_LIMIT_WINDOW_SECONDS = 60


def _wants_stream(payload) -> bool:
	return str(payload.get("stream", "")).strip().lower() in ("1", "true", "yes")


def _resolve_switch_user(context: RequestContext, current_user: str):
	"""Return the user `frappe.set_user` should switch to for this request,
	or None if no switch is needed.

	Only API-key and OAuth-bearer requests are switched: session-authenticated
	requests already carry the correct `frappe.session.user` from the
	cookie lookup, and unauthenticated (Guest) requests to allow_guest
	endpoints must keep `frappe.session.user == "Guest"`.
	"""
	if context.auth_mode in (AuthMode.API_KEY, AuthMode.OAUTH) and context.user and context.user != current_user:
		return context.user
	return None


def _hit_rate_limit(counter: str, limit: int, ip_based: bool) -> None:
	"""Count one request against `counter`; raise `RateLimitError` when over `limit`.

	Thin wrapper over `frappe.rate_limiter.rate_limit` (redis-backed fixed
	window) so tests can patch a single seam.
	"""
	from huf.rate_limit_compat import hit_counter

	try:
		hit_counter(counter, limit, RATE_LIMIT_WINDOW_SECONDS, ip_based)
	except frappe.RateLimitExceededError:
		raise RateLimitError(retry_after=RATE_LIMIT_WINDOW_SECONDS)


def _enforce_rate_limit(context: RequestContext, requires_auth: bool) -> None:
	"""Apply the per-key (API key), per-token (OAuth) or per-IP (unauthenticated) limit."""
	if context.auth_mode == AuthMode.API_KEY and context.credential_id:
		limit = context.credential_rate_limit
		if not isinstance(limit, int) or limit <= 0:
			limit = DEFAULT_KEY_RATE_LIMIT_PER_MINUTE
		_hit_rate_limit(f"huf-api-v1-key:{context.credential_id}", limit, ip_based=False)
	elif context.auth_mode == AuthMode.OAUTH and context.credential_id:
		# Per OAuth token; site config ``huf_api_v1_oauth_rate_limit_per_minute`` overrides.
		limit = frappe.conf.get("huf_api_v1_oauth_rate_limit_per_minute")
		if not isinstance(limit, int) or limit <= 0:
			limit = DEFAULT_KEY_RATE_LIMIT_PER_MINUTE
		_hit_rate_limit(f"huf-api-v1-oauth:{context.credential_id}", limit, ip_based=False)
	elif not requires_auth:
		_hit_rate_limit("huf-api-v1-ip", UNAUTHENTICATED_IP_RATE_LIMIT_PER_MINUTE, ip_based=True)


UNSAFE_METHODS = frozenset(("POST", "PUT", "PATCH", "DELETE"))


def _enforce_session_csrf(context: RequestContext) -> None:
	"""Defense in depth: cookie-authenticated mutating requests must carry the session CSRF token.

	Frappe's ``HTTPRequest.validate_csrf_token`` already runs for every request, but it skips the
	check when the session has no token and accepts a same-site Referer/Origin instead. For the
	public API (e.g. ``/auth/device/approve``) we fail closed: the ``X-Frappe-CSRF-Token`` header
	must match the session token. API-key and OAuth requests carry no ambient cookie and are exempt.
	"""
	if context.auth_mode != AuthMode.SESSION or not context.user or context.user == "Guest":
		return
	if _request_method() not in UNSAFE_METHODS or frappe.conf.get("ignore_csrf"):
		return
	saved = (getattr(getattr(frappe.local, "session", None), "data", None) or {}).get("csrf_token")
	supplied = frappe.get_request_header("X-Frappe-CSRF-Token") or ""
	if not saved or not hmac.compare_digest(str(saved).encode(), str(supplied).encode()):
		raise AuthorizationError("Invalid or missing CSRF token")


def _request_method() -> str | None:
	return getattr(frappe.request, "method", None) if frappe.request else None


def _match_route(endpoint: str):
	"""Resolve `endpoint` (the path after ROUTE_PREFIX) to a (handler, requires_auth) pair.

	`handler` is always callable as `handler(context)`. Returns None if no route matches.
	"""
	matched = registry.match(endpoint, _request_method())
	if matched is None:
		return None
	route, params = matched
	handler = route.resolve_handler()
	return (lambda context, _h=handler, _p=params: _h(context, **_p)), route.requires_auth


class ApiV1Router(BaseRenderer):
	"""Page renderer that dispatches requests under `/huf/api/v1/<endpoint>`."""

	def can_render(self) -> bool:
		"""Determine if this renderer should handle the current path."""
		return self.path == "huf/api/v1" or self.path.startswith(ROUTE_PREFIX)

	def render(self):
		"""Resolve the endpoint, build a RequestContext, and dispatch."""
		endpoint = frappe.form_dict.get("endpoint")
		if not endpoint and self.path.startswith(ROUTE_PREFIX):
			endpoint = self.path[len(ROUTE_PREFIX):]
		endpoint = (endpoint or "").strip("/")
		take_response_headers()  # drop anything a previous request in this process left behind

		route = _match_route(endpoint)
		fallback_request_id = RequestContext(
			user=frappe.session.user, auth_mode=AuthMode.SESSION
		).request_id

		if route is None:
			return self._render_error(NotFoundError(f"Unknown endpoint: '{endpoint}'"), fallback_request_id)

		handler, requires_auth = route

		try:
			# Keyed on the resolved endpoint, as the handler is, so no other spelling of the path skips it.
			if endpoint == "mcp":
				context = resolve_mcp_principal(frappe.request)
			else:
				context = self._build_context(requires_auth)
			_enforce_session_csrf(context)
			previous_user = frappe.session.user
			try:
				switch_user = _resolve_switch_user(context, previous_user)
				if switch_user:
					# Frappe clears the parsed arguments when it switches users.
					request_args = frappe._dict(frappe.local.form_dict)
					frappe.set_user(switch_user)
					frappe.local.form_dict = request_args

				# After the user switch so the per-key counter is attributed to the key.
				_enforce_rate_limit(context, requires_auth)

				matched = registry.match(endpoint, _request_method())
				route_def = matched[0] if matched else None
				if route_def is not None and route_def.streaming_variant and _wants_stream(frappe.local.form_dict):
					return registry.handle_responses_stream(context)

				with request_restriction(context.credential_agent_restriction):
					data = handler(context)
				if hasattr(data, "iter_encoded") or hasattr(data, "get_data"):
					return data  # pre-built werkzeug Response (e.g. run-event SSE)
				if route_def is not None and route_def.raw_response:
					return self._render_raw(data)
				return self._render_success(data, context.request_id)
			finally:
				if frappe.session.user != previous_user:
					frappe.set_user(previous_user)
		except ApiError as exc:
			return self._render_error(exc, fallback_request_id)
		except Exception as exc:
			frappe.log_error(frappe.get_traceback(), "Huf API v1 Router Error")
			generic_error = ApiError(f"Internal error. Request ID: {fallback_request_id}")
			return self._render_error(generic_error, fallback_request_id)

	def _build_context(self, requires_auth: bool) -> RequestContext:
		"""Resolve the request's principal, or fall back to an anonymous
		Guest context for endpoints that do not require auth."""
		if not requires_auth:
			try:
				return resolve_principal(frappe.request)
			except ApiError:
				return RequestContext(user=frappe.session.user, auth_mode=AuthMode.SESSION)

		# For auth-required endpoints, AuthenticationError propagates to the
		# caller (render()), which supplies its own fallback request_id.
		return resolve_principal(frappe.request)

	def _render_success(self, data: dict, request_id: str):
		body = success_response(data, request_id)
		headers = {"Content-Type": "application/json; charset=utf-8", **version_headers(), **take_response_headers()}
		return self.build_response(json.dumps(body), headers=headers)

	def _render_raw(self, document: dict):
		"""Render `document` as-is (no envelope), e.g. the OpenAPI spec."""
		headers = {"Content-Type": "application/json; charset=utf-8", **version_headers()}
		return self.build_response(json.dumps(document), headers=headers)

	def _render_error(self, exc: ApiError, request_id: str = None):
		body = error_response(exc, request_id=request_id)
		headers = {"Content-Type": "application/json; charset=utf-8", **version_headers()}
		if isinstance(exc, RateLimitError):
			headers["Retry-After"] = str(exc.retry_after)
		return self.build_response(
			json.dumps(body), headers=headers, http_status_code=exc.status_code
		)
