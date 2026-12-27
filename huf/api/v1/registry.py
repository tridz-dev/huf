"""Declarative route table for the Huf public developer API (v1).

Single source of truth for routing, scope requirements and the generated
OpenAPI document. `router.py` dispatches from `ROUTES`, `openapi.py`
renders it, and `scopes.ACTION_SCOPES` is derived from it.

Handlers are referenced lazily (`"module:attr"` dotted strings resolved on
first call) so this module imports nothing from `huf.api.v1.endpoints`.
That keeps `scopes.py` -> `registry.py` free of import cycles, since the
endpoint modules themselves import `huf.api.v1.scopes`.

Path templates use `{name}` placeholders (e.g. `/agents/{agent_id}`).
Paths are stored relative to the `/huf/api/v1` prefix.

Matching is by path first; the HTTP method only selects between several
routes sharing one path. A request whose method matches no route on a known
path still falls back to the first route on that path, because the original
router dispatched on path alone (handlers such as conversations branch on
the method themselves). This preserves existing behaviour exactly.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field

import frappe

from huf.api.v1.context import RequestContext
from huf.api.v1.errors import ValidationError

API_PREFIX = "/huf/api/v1"


@dataclass(frozen=True)
class Route:
	"""One v1 endpoint."""

	method: str
	path: str
	operation_id: str
	summary: str
	handler: str | Callable
	scope: str | None = None
	requires_auth: bool = True
	scope_exempt: bool = False  # authenticated, but needs no credential scope (e.g. /me)
	action: str | None = None
	tags: tuple[str, ...] = ()
	request_schema: str | dict | None = None
	response_schema: str | dict | None = None
	raw_response: bool = False
	streaming_variant: bool = False
	query_params: tuple[str, ...] = ()
	segments: tuple[str, ...] = field(init=False, default=())

	def __post_init__(self):
		object.__setattr__(self, "segments", tuple(s for s in self.path.split("/") if s))

	@property
	def path_params(self) -> tuple[str, ...]:
		return tuple(_PARAM_RE.fullmatch(s).group(1) for s in self.segments if _PARAM_RE.fullmatch(s))

	def resolve_handler(self) -> Callable:
		if callable(self.handler):
			return self.handler
		module_name, _, attr = self.handler.partition(":")
		return getattr(importlib.import_module(module_name), attr)

	@property
	def openapi_path(self) -> str:
		"""The path template with `{name:path}` written as `{name}` (OpenAPI has no greedy parameters)."""
		return _GREEDY_RE.sub(lambda m: "{" + m.group(1) + "}", self.path)

	def match_segments(self, segments: list[str]) -> dict | None:
		"""Return path params if `segments` fit this route's template, else None.

		One `{name:path}` segment is greedy: it takes every segment the fixed ones around it leave over,
		joined with `/`, so a name such as `team/prod` fits in a URL.
		"""
		greedy = next((i for i, s in enumerate(self.segments) if _GREEDY_RE.fullmatch(s)), None)
		if greedy is None:
			return _match_fixed(self.segments, segments)
		tail = len(self.segments) - greedy - 1
		if len(segments) < greedy + 1 + tail:
			return None
		cut = len(segments) - tail
		params = _match_fixed(self.segments[:greedy], segments[:greedy])
		rest = _match_fixed(self.segments[greedy + 1 :], segments[cut:])
		if params is None or rest is None:
			return None
		params[_GREEDY_RE.fullmatch(self.segments[greedy]).group(1)] = "/".join(segments[greedy:cut])
		return {**params, **rest}


_PARAM_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::path)?\}")
_GREEDY_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*):path\}")


def _match_fixed(templates, actual) -> dict | None:
	if len(templates) != len(actual):
		return None
	params = {}
	for template, value in zip(templates, actual):
		param = _PARAM_RE.fullmatch(template)
		if param:
			params[param.group(1)] = value
		elif template != value:
			return None
	return params


# --- adapters for routes whose handler needs request-payload parsing ---------


def _payload_agent_and_input() -> tuple[str, str]:
	payload = frappe.local.form_dict
	agent_id = payload.get("agent_id") or payload.get("agent")
	input_text = payload.get("input") or payload.get("input_text") or payload.get("prompt")
	if not agent_id:
		raise ValidationError("agent_id is required.")
	if not input_text:
		raise ValidationError("input is required.")
	return agent_id, input_text


def handle_ping(context: RequestContext, **_params) -> dict:
	"""GET /huf/api/v1/ping - unauthenticated health check."""
	return {"status": "ok", "version": "v1"}


def handle_openapi(context: RequestContext, **_params) -> dict:
	"""GET /huf/api/v1/openapi.json - generated OpenAPI document."""
	from huf.api.v1.openapi import get_openapi_spec

	return get_openapi_spec()


def handle_conversations(context: RequestContext, **_params) -> dict:
	"""POST creates a conversation, GET lists the caller's own conversations."""
	from huf.api.v1.endpoints.conversations import handle_create_conversation, handle_list_conversations

	if frappe.request and frappe.request.method == "POST":
		payload = frappe.local.form_dict
		agent_id = payload.get("agent_id") or payload.get("agent")
		if not agent_id:
			raise ValidationError("agent_id is required to create a conversation.")
		return handle_create_conversation(context, agent_id=agent_id, title=payload.get("title"))
	return handle_list_conversations(context, agent_id=frappe.local.form_dict.get("agent_id"))


def handle_responses(context: RequestContext, **_params) -> dict:
	"""POST /huf/api/v1/responses - run an agent turn (sync, queue-first)."""
	from huf.api.v1.endpoints.responses import handle_create_response

	agent_id, input_text = _payload_agent_and_input()
	return handle_create_response(
		context,
		agent_id=agent_id,
		input_text=input_text,
		conversation_id=frappe.local.form_dict.get("conversation_id"),
	)


def handle_responses_stream(context: RequestContext, **_params):
	"""POST /huf/api/v1/responses with `stream=true` - SSE variant."""
	from huf.api.v1.endpoints.responses_stream import handle_stream_response

	agent_id, input_text = _payload_agent_and_input()
	return handle_stream_response(
		context,
		agent_id=agent_id,
		input_text=input_text,
		conversation_id=frappe.local.form_dict.get("conversation_id"),
	)


def _ep(module: str, attr: str, *path_params: str) -> Callable:
	"""Lazy adapter calling `huf.api.v1.endpoints.<module>.<attr>(context, *path_params)`."""

	def call(context: RequestContext, **params):
		fn = getattr(importlib.import_module(f"huf.api.v1.endpoints.{module}"), attr)
		return fn(context, *(params[p] for p in path_params))

	call.__name__ = f"{module}_{attr}"
	return call


def _ep_no_params(module: str, attr: str) -> Callable:
	return _ep(module, attr)


# --- the table ----------------------------------------------------------------

ROUTES: tuple[Route, ...] = (
	Route(
		"GET", "/ping", "ping", "Health check", handle_ping,
		requires_auth=False, tags=("system",), response_schema="Ping",
	),
	Route(
		"GET", "/openapi.json", "getOpenApi", "OpenAPI document for this API", handle_openapi,
		requires_auth=False, tags=("system",), raw_response=True, response_schema="OpenApiDocument",
	),
	Route(
		"GET", "/me", "me", "Resolved principal for the current request",
		_ep_no_params("identity", "handle_me"),
		scope_exempt=True, tags=("identity",), response_schema="Principal",
	),
	Route(
		"POST", "/auth/device/code", "deviceCode", "Start a CLI device-code login",
		_ep_no_params("auth_device", "handle_device_code"),
		requires_auth=False, tags=("auth",), request_schema="DeviceCodeRequest",
		response_schema="DeviceCode",
	),
	Route(
		"POST", "/auth/device/token", "deviceToken",
		"Poll for the API key once the login is approved (RFC 8628 error codes)",
		_ep_no_params("auth_device", "handle_device_token"),
		requires_auth=False, tags=("auth",), request_schema="DeviceTokenRequest",
		response_schema="DeviceToken",
	),
	Route(
		"GET", "/auth/device/lookup", "deviceLookup", "Describe a pending device login (browser session only)",
		_ep_no_params("auth_device", "handle_device_lookup"),
		scope_exempt=True, tags=("auth",), query_params=("user_code",), response_schema="DeviceLogin",
	),
	Route(
		"POST", "/auth/device/approve", "deviceApprove", "Approve or deny a device login (browser session only)",
		_ep_no_params("auth_device", "handle_device_approve"),
		scope_exempt=True, tags=("auth",), request_schema="DeviceApproveRequest",
		response_schema="DeviceApproval",
	),
	Route(
		"GET", "/agents", "listAgents", "List agents the caller can use",
		_ep_no_params("agents", "handle_list_agents"),
		scope="agents:read", action="agents:list", tags=("agents",), response_schema="AgentList",
	),
	Route(
		"GET", "/agents/{agent_id}", "getAgent", "Get one agent",
		_ep("agents", "handle_get_agent", "agent_id"),
		scope="agents:read", action="agents:get", tags=("agents",), response_schema="Agent",
	),
	Route(
		"GET", "/conversations", "listConversations", "List the caller's conversations",
		handle_conversations,
		scope="conversations:read", action="conversations:list", tags=("conversations",),
		query_params=("agent_id",), response_schema="ConversationList",
	),
	Route(
		"POST", "/conversations", "createConversation", "Create a conversation",
		handle_conversations,
		scope="conversations:write", action="conversations:create", tags=("conversations",),
		request_schema="CreateConversationRequest", response_schema="Conversation",
	),
	Route(
		"GET", "/conversations/{conversation_id}", "getConversation", "Get one conversation",
		_ep("conversations", "handle_get_conversation", "conversation_id"),
		scope="conversations:read", action="conversations:get", tags=("conversations",),
		response_schema="Conversation",
	),
	Route(
		"GET", "/conversations/{conversation_id}/messages", "listMessages",
		"List messages in a conversation",
		_ep("conversations", "handle_list_messages", "conversation_id"),
		scope="conversations:read", action="conversations:messages", tags=("conversations",),
		response_schema="MessageList",
	),
	Route(
		"POST", "/responses", "createResponse",
		"Run an agent turn (JSON, or SSE when stream=true)", handle_responses,
		scope="agents:run", action="responses:create", tags=("responses",),
		request_schema="CreateResponseRequest", response_schema="Run", streaming_variant=True,
	),
	Route(
		"GET", "/runs/{run_id}", "getRun", "Get one agent run",
		_ep("runs", "handle_get_run", "run_id"),
		scope="conversations:read", action="runs:get", tags=("runs",), response_schema="Run",
	),
	Route(
		"GET", "/runs", "listRuns", "List the caller's runs (filter, cursor-paginated)",
		_ep_no_params("runs", "handle_list_runs"),
		scope="runs:read", action="runs:list", tags=("runs",),
		query_params=("agent_id", "status", "since", "limit", "cursor"), response_schema="RunList",
	),
	Route(
		"GET", "/runs/{run_id}/events", "listRunEvents",
		"Replay a run's events (JSON, or SSE with Accept: text/event-stream); resume with Last-Event-ID or ?after=",
		_ep("runs_events", "handle_run_events", "run_id"),
		scope="runs:read", action="runs:events", tags=("runs",),
		query_params=("after",), response_schema="RunEventList",
	),
	Route(
		"POST", "/runs/{run_id}/cancel", "cancelRun", "Request cooperative cancellation of a run (idempotent)",
		_ep("runs", "handle_cancel_run", "run_id"),
		scope="runs:cancel", action="runs:cancel", tags=("runs",), response_schema="Run",
	),
	Route(
		"POST", "/runs/{run_id}/resume", "resumeRun", "Resume a waiting run (approve/deny a tool, or flow input)",
		_ep("runs", "handle_resume_run", "run_id"),
		scope="agents:run", action="runs:resume", tags=("runs",),
		request_schema="ResumeRunRequest", response_schema="Run",
	),
	Route(
		"GET", "/approvals", "listApprovals", "List pending approvals the caller may decide",
		_ep_no_params("approvals", "handle_list_approvals"),
		scope="approvals:read", tags=("approvals",),
		query_params=("source", "limit"), response_schema="ApprovalList",
	),
	Route(
		"POST", "/approvals/{approval_id}/decision", "decideApproval", "Approve or deny one pending approval (idempotent)",
		_ep("approvals", "handle_decide_approval", "approval_id"),
		scope="approvals:decide", tags=("approvals",),
		request_schema="DecideApprovalRequest", response_schema="ApprovalDecision",
	),
	Route(
		"GET", "/knowledge/sources", "listKnowledgeSources", "List knowledge sources the caller can read",
		_ep_no_params("knowledge", "handle_list_sources"),
		scope="knowledge:read", tags=("knowledge",),
		query_params=("limit", "offset"), response_schema="KnowledgeSourceList",
	),
	Route(
		"POST", "/knowledge/sources", "createKnowledgeSource", "Create a credential-free knowledge source",
		_ep_no_params("knowledge", "handle_create_source"),
		scope="knowledge:write", tags=("knowledge",),
		request_schema="CreateKnowledgeSourceRequest", response_schema="KnowledgeSource",
	),
	Route(
		"GET", "/knowledge/sources/{source_id}", "getKnowledgeSource", "Get one knowledge source",
		_ep("knowledge", "handle_get_source", "source_id"),
		scope="knowledge:read", tags=("knowledge",),
		response_schema="KnowledgeSource",
	),
	Route(
		"POST", "/knowledge/sources/{source_id}/imports", "startKnowledgeImport",
		"Start a bulk import (Upload, Zip, Directory, S3 or SFTP)",
		_ep("knowledge", "handle_start_import", "source_id"),
		scope="knowledge:write", tags=("knowledge",),
		request_schema="StartKnowledgeImportRequest", response_schema="KnowledgeImport",
	),
	Route(
		"POST", "/knowledge/sources/{source_id}/search", "searchKnowledgeSource",
		"Search one knowledge source",
		_ep("knowledge", "handle_search_source", "source_id"),
		scope="knowledge:read", tags=("knowledge",),
		request_schema="SearchKnowledgeRequest", response_schema="KnowledgeSearchResult",
	),
	Route(
		"GET", "/knowledge/imports/{import_id}", "getKnowledgeImport", "Import status and progress",
		_ep("knowledge", "handle_get_import", "import_id"),
		scope="knowledge:read", tags=("knowledge",),
		query_params=("include_items", "limit", "offset"), response_schema="KnowledgeImport",
	),
	Route(
		"POST", "/knowledge/imports/{import_id}/cancel", "cancelKnowledgeImport", "Cancel an active import",
		_ep("knowledge", "handle_cancel_import", "import_id"),
		scope="knowledge:write", tags=("knowledge",),
		response_schema="KnowledgeImport",
	),
)

# --- read-only catalogue (T07-PR4) --------------------------------------------

_CATALOGUE_QUERY = ("limit", "offset", "q")


def _catalogue_routes() -> tuple[Route, ...]:
	# (path segment, id param, operation noun, plural noun, scope, schema, extra filters)
	resources = (
		("tools", "tool_id", "Tool", "Tools", "tools:read", "Tool", ("types", "tool_type")),
		("skills", "skill_id", "Skill", "Skills", "skills:read", "Skill", ("status", "skill_category", "source_type")),
		("mcp-servers", "mcp_server_id", "McpServer", "McpServers", "mcp:read", "McpServer", ("enabled", "transport_type")),
		("providers", "provider_id", "Provider", "Providers", "providers:read", "Provider", ("provider_brand",)),
		("gateways", "gateway_id", "Gateway", "Gateways", "gateways:read", "Gateway", ("provider", "is_enabled")),
		("flows", "flow_id", "Flow", "Flows", "flows:read", "Flow", ("status", "category")),
		("procedures", "procedure_id", "Procedure", "Procedures", "procedures:read", "Procedure", ("status", "tier", "approval_status")),
	)
	routes = []
	for segment, param, noun, plural, scope, schema, filters in resources:
		attr = segment.replace("-", "_")
		singular = attr[:-1] if attr.endswith("s") else attr
		routes.append(Route(
			"GET", f"/{segment}", f"list{plural}", f"List {segment}",
			_ep_no_params("catalogue.api", f"handle_list_{attr}"),
			scope=scope, tags=("catalogue",),
			query_params=_CATALOGUE_QUERY + filters, response_schema=f"{schema}List",
		))
		routes.append(Route(
			"GET", f"/{segment}/{{{param}}}", f"get{noun}", f"Get one {singular.replace('_', ' ')}",
			_ep("catalogue.api", f"handle_get_{singular}", param),
			scope=scope, tags=("catalogue",), response_schema=schema,
		))
	routes.append(Route(
		"GET", "/monitoring/health", "getMonitoringHealth", "Run health counts for a time window",
		_ep_no_params("catalogue.api", "handle_health"),
		scope="runs:read", tags=("monitoring",),
		query_params=("window_hours",), response_schema="MonitoringHealth",
	))
	routes.append(Route(
		"GET", "/monitoring/failed-runs", "listFailedRuns", "Recent failed agent runs",
		_ep_no_params("catalogue.api", "handle_failed_runs"),
		scope="runs:read", tags=("monitoring",),
		query_params=("limit", "offset", "window_hours", "agent_id"), response_schema="FailedRunList",
	))
	return tuple(routes)


ROUTES = ROUTES + _catalogue_routes()

# --- declarative config plan/apply (T07-PR6) ------------------------------------

ROUTES = ROUTES + (
	Route(
		"POST", "/config/plan", "planConfig",
		"Diff declarative manifests against live state (writes nothing)",
		_ep_no_params("config_apply", "handle_plan"),
		scope="config:apply", tags=("config",),
		request_schema="ConfigManifestRequest", response_schema="ConfigPlan",
	),
	Route(
		"POST", "/config/apply", "applyConfig",
		"Idempotently apply declarative manifests (dry_run and atomic options)",
		_ep_no_params("config_apply", "handle_apply"),
		scope="config:apply", tags=("config",),
		request_schema="ConfigManifestRequest", response_schema="ConfigApplyResult",
	),

)

from huf.api.v1.channel_session.routes import build_channel_routes  # noqa: E402
from huf.api.v1.sandbox_hosts.routes import build_sandbox_host_routes  # noqa: E402
from huf.api.v1.site_time.routes import build_site_time_routes  # noqa: E402
from huf.api.v1.user_roles.routes import build_user_roles_routes  # noqa: E402
from huf.api.v1.registry_config import build_config_routes  # noqa: E402
from huf.api.v1.registry_decisions import build_decision_routes  # noqa: E402
from huf.api.v1.events.routes import build_event_routes  # noqa: E402

ROUTES = ROUTES + build_config_routes(Route, _ep, _ep_no_params)
ROUTES = ROUTES + build_channel_routes(Route, _ep, _ep_no_params)
ROUTES = ROUTES + build_sandbox_host_routes(Route, _ep, _ep_no_params)
ROUTES = ROUTES + build_site_time_routes(Route, _ep, _ep_no_params)
ROUTES = ROUTES + build_user_roles_routes(Route, _ep, _ep_no_params)

ROUTES = ROUTES + build_decision_routes(Route, _ep, _ep_no_params)

ROUTES = ROUTES + build_event_routes(Route, _ep, _ep_no_params)

# --- MCP: discover and invoke published capabilities (T07-PR11) ---------------------

ROUTES = ROUTES + (
	Route(
		"POST", "/mcp", "mcpJsonRpc",
		"MCP JSON-RPC endpoint: discover and invoke published capabilities (API key or OAuth only)",
		"huf.ai.external.dispatch:handle_mcp_request",
		scope="mcp:read", tags=("mcp",), raw_response=True,
		request_schema="McpRequest", response_schema="McpResponse",
	),
)

# Extra action -> scope pairs that are not backed by a route in this PR.
EXTRA_ACTION_SCOPES = {"responses:stream": "agents:run", "channels:reply": "channels:reply"}


def all_routes() -> tuple[Route, ...]:
	"""Core routes plus those installed apps register through the ``huf_api_v1_routes`` hook (see ``extensions``)."""
	from huf.api.v1.extensions import extension_routes

	return ROUTES + extension_routes(ROUTES)


def find_routes(path: str) -> list[Route]:
	"""All routes matching `path` (relative to the prefix), ignoring method."""
	return [r for r, _ in _matches(path)]


def _matches(path: str):
	segments = [s for s in path.split("/") if s]
	for route in all_routes():
		params = route.match_segments(segments)
		if params is not None:
			yield route, params


def match(path: str, method: str | None = None) -> tuple[Route, dict] | None:
	"""Resolve `path` (+ optional HTTP method) to `(route, path_params)`, or None."""
	candidates = list(_matches(path))
	if not candidates:
		return None
	if method:
		for route, params in candidates:
			if route.method == method.upper():
				return route, params
	return candidates[0]


def derived_action_scopes() -> dict[str, str]:
	scopes = {r.action: r.scope for r in ROUTES if r.action and r.scope}
	scopes.update(EXTRA_ACTION_SCOPES)
	return scopes
