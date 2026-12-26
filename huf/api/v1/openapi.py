"""OpenAPI 3.1 generator for the Huf public developer API (v1).

The document is built entirely from `huf.api.v1.registry.ROUTES`, so adding
a route to the registry is all it takes to document it. Schemas referenced
by name from routes live in `SCHEMAS` below.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from huf.api.v1.registry import API_PREFIX, ROUTES, Route
from huf.api.v1.scopes import ALLOWED_SCOPES

OPENAPI_VERSION = "3.1.0"

_OBJECT = {"type": "object", "additionalProperties": True}


def _list_of(item_ref: str) -> dict:
	return {
		"type": "object",
		"properties": {
			"items": {"type": "array", "items": {"$ref": f"#/components/schemas/{item_ref}"}},
			"limit": {"type": "integer"},
			"next_cursor": {"type": ["string", "null"]},
		},
		"additionalProperties": True,
	}


def _decision_schemas() -> dict[str, dict]:
	"""Versioned JSON Schemas under `schemas/decision/`, keyed by their `title`."""
	out = {}
	for path in sorted((Path(__file__).parent / "schemas" / "decision").glob("*.json")):
		doc = json.loads(path.read_text())
		doc.pop("$schema", None)
		doc.pop("$id", None)
		out[doc.pop("title")] = doc
	return out


def _catalogue_item() -> dict:
	return {"type": "object", "properties": {"id": {"type": "string"}}, "additionalProperties": True}


SCHEMAS: dict[str, dict] = {
	"Meta": {"type": "object", "additionalProperties": True},
	"ErrorEnvelope": {
		"type": "object",
		"required": ["error"],
		"properties": {
			"error": {
				"type": "object",
				"required": ["code", "message"],
				"properties": {
					"code": {"type": "string"},
					"message": {"type": "string"},
					"request_id": {"type": ["string", "null"]},
					"details": {
						"type": "object",
						"description": "Optional context, e.g. decision_call and a sanitised provider_error for a failed run.",
						"additionalProperties": True,
					},
				},
			}
		},
	},
	"Ping": {
		"type": "object",
		"properties": {"status": {"type": "string"}, "version": {"type": "string"}},
	},
	"OpenApiDocument": {"type": "object", "additionalProperties": True},
	"Principal": {
		"type": "object",
		"properties": {"user": {"type": "string"}, "auth_mode": {"type": "string"}},
		"additionalProperties": True,
	},
	"DeviceCodeRequest": {
		"type": "object",
		"properties": {
			"scopes": {"type": "array", "items": {"type": "string"}},
			"client_name": {"type": "string"},
		},
	},
	"DeviceCode": {
		"type": "object",
		"properties": {
			"device_code": {"type": "string"},
			"user_code": {"type": "string"},
			"verification_uri": {"type": "string"},
			"verification_uri_complete": {"type": "string"},
			"expires_in": {"type": "integer"},
			"interval": {"type": "integer"},
		},
	},
	"DeviceTokenRequest": {
		"type": "object",
		"required": ["device_code"],
		"properties": {"device_code": {"type": "string"}},
	},
	"DeviceToken": {
		"type": "object",
		"properties": {
			"token_type": {"type": "string"},
			"api_key": {"type": "string", "description": "Shown once; send as X-Huf-Api-Key."},
			"key_id": {"type": "string"},
			"user": {"type": "string"},
			"scopes": {"type": "array", "items": {"type": "string"}},
			"expires_at": {"type": "string"},
		},
	},
	"DeviceLogin": {
		"type": "object",
		"properties": {
			"client_name": {"type": "string"},
			"requested_scopes": {"type": "array", "items": {"type": "string"}},
			"expires_at": {"type": "string"},
		},
		"additionalProperties": True,
	},
	"DeviceApproveRequest": {
		"type": "object",
		"required": ["user_code"],
		"properties": {
			"user_code": {"type": "string"},
			"decision": {"type": "string", "enum": ["approve", "deny"]},
			"scopes": {"type": "array", "items": {"type": "string"}},
			"expires_in_days": {"type": "integer"},
			"label": {"type": "string"},
		},
	},
	"DeviceApproval": {
		"type": "object",
		"properties": {"status": {"type": "string"}},
		"additionalProperties": True,
	},
	"Agent": {
		"type": "object",
		"properties": {"id": {"type": "string"}, "name": {"type": "string"}},
		"additionalProperties": True,
	},
	"AgentList": _list_of("Agent"),
	"Conversation": {
		"type": "object",
		"properties": {"id": {"type": "string"}, "agent_id": {"type": "string"}, "title": {"type": "string"}},
		"additionalProperties": True,
	},
	"ConversationList": _list_of("Conversation"),
	"Message": {
		"type": "object",
		"properties": {"id": {"type": "string"}, "role": {"type": "string"}, "content": {"type": "string"}},
		"additionalProperties": True,
	},
	"MessageList": _list_of("Message"),
	"Run": {
		"type": "object",
		"properties": {
			"id": {"type": "string"},
			"agent_id": {"type": "string"},
			"conversation_id": {"type": ["string", "null"]},
			"status": {"type": "string"},
			"output": {"type": ["string", "null"]},
		},
		"additionalProperties": True,
	},
	"RunList": _list_of("Run"),
	"RunEvent": {
		"type": "object",
		"required": ["id", "type", "data"],
		"properties": {
			"id": {"type": "string"},
			"type": {
				"type": "string",
				"enum": [
					"run.started", "message.delta", "tool.call", "tool.result",
					"approval.required", "run.completed", "run.failed",
				],
			},
			"created_at": {"type": ["string", "null"]},
			"data": {"type": "object", "additionalProperties": True},
		},
	},
	"RunEventList": {
		"type": "object",
		"properties": {
			"run_id": {"type": "string"},
			"items": {"type": "array", "items": {"$ref": "#/components/schemas/RunEvent"}},
			"last_event_id": {"type": ["string", "null"]},
			"terminal": {"type": "boolean"},
		},
		"additionalProperties": True,
	},
	"ResumeRunRequest": {
		"type": "object",
		"properties": {
			"decision": {"type": "string", "enum": ["approve", "deny"]},
			"approval_id": {"type": "string"},
			"input": {"type": ["object", "string"]},
		},
	},
	"Approval": {
		"type": "object",
		"properties": {
			"id": {"type": "string"},
			"source": {"type": "string", "enum": ["agent_execution", "agent_tool_confirmation"]},
			"status": {"type": "string"},
			"agent_id": {"type": ["string", "null"]},
			"requested_by": {"type": ["string", "null"]},
			"expires_at": {"type": ["string", "null"]},
			"summary": {"type": "object", "additionalProperties": True},
		},
		"additionalProperties": True,
	},
	"ApprovalList": _list_of("Approval"),
	"ApprovalDecision": {
		"type": "object",
		"properties": {
			"id": {"type": "string"},
			"source": {"type": "string"},
			"decision": {"type": "string", "enum": ["approve", "deny"]},
			"status": {"type": "string"},
			"decided_by": {"type": ["string", "null"]},
			"idempotent_replay": {"type": "boolean"},
		},
		"additionalProperties": True,
	},
	"DecideApprovalRequest": {
		"type": "object",
		"required": ["decision"],
		"properties": {
			"decision": {"type": "string", "enum": ["approve", "deny"]},
			"comment": {"type": "string"},
		},
	},
	"KnowledgeSource": {
		"type": "object",
		"properties": {"id": {"type": "string"}, "name": {"type": "string"}, "status": {"type": "string"}},
		"additionalProperties": True,
	},
	"KnowledgeSourceList": {
		"type": "object",
		"properties": {
			"sources": {"type": "array", "items": {"$ref": "#/components/schemas/KnowledgeSource"}},
			"has_more": {"type": "boolean"},
			"cursor": {"type": ["integer", "null"]},
		},
		"additionalProperties": True,
	},
	"CreateKnowledgeSourceRequest": {
		"type": "object",
		"required": ["source_name"],
		"properties": {
			"source_name": {"type": "string"},
			"description": {"type": "string"},
			"knowledge_type": {"type": "string", "enum": ["sqlite_fts", "sqlite_vec", "sqlite_hybrid"]},
			"scope": {"type": "string", "enum": ["Site", "Workspace", "Agent", "Global"]},
		},
	},
	"StartKnowledgeImportRequest": {
		"type": "object",
		"required": ["source_kind", "config"],
		"properties": {
			"source_kind": {"type": "string", "enum": ["Upload", "Zip", "Directory", "S3", "SFTP"]},
			"config": {"type": "object", "additionalProperties": True},
		},
	},
	"KnowledgeImport": {
		"type": "object",
		"properties": {
			"id": {"type": "string"},
			"status": {"type": "string"},
			"progress": {"type": "number"},
		},
		"additionalProperties": True,
	},
	"SearchKnowledgeRequest": {
		"type": "object",
		"required": ["query"],
		"properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}},
	},
	"KnowledgeSearchResult": {"type": "object", "additionalProperties": True},
	"ConfigManifestRequest": {
		"type": "object",
		"description": "Provide one of manifests (list), manifest (object) or yaml (string).",
		"properties": {
			"manifests": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
			"manifest": {"type": "object", "additionalProperties": True},
			"yaml": {"type": "string"},
			"dry_run": {"type": "boolean"},
			"atomic": {"type": "boolean"},
		},
	},
	"ConfigPlan": {
		"type": "object",
		"properties": {
			"ok": {"type": "boolean"},
			"dry_run": {"type": "boolean"},
			"summary": {"type": "object", "additionalProperties": {"type": "integer"}},
			"items": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
		},
		"additionalProperties": True,
	},
	"ConfigApplyResult": {
		"type": "object",
		"properties": {
			"ok": {"type": "boolean"},
			"applied": {"type": "boolean"},
			"atomic": {"type": "boolean"},
			"summary": {"type": "object", "additionalProperties": {"type": "integer"}},
			"items": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
		},
		"additionalProperties": True,
	},
	"McpRequest": {
		"type": "object",
		"required": ["jsonrpc", "method"],
		"properties": {
			"jsonrpc": {"const": "2.0"},
			"id": {"type": ["string", "integer"]},
			"method": {"type": "string", "enum": ["initialize", "ping", "tools/list", "tools/call"]},
			"params": {"type": "object", "additionalProperties": True},
		},
	},
	"McpResponse": {
		"type": "object",
		"properties": {
			"jsonrpc": {"const": "2.0"},
			"id": {"type": ["string", "integer", "null"]},
			"result": {"type": "object", "additionalProperties": True},
			"error": {"type": "object", "additionalProperties": True},
		},
	},
	"ToolList": _list_of("Tool"),
	"SkillList": _list_of("Skill"),
	"McpServerList": _list_of("McpServer"),
	"ProviderList": _list_of("Provider"),
	"GatewayList": _list_of("Gateway"),
	"FlowList": _list_of("Flow"),
	"ProcedureList": _list_of("Procedure"),
	"FailedRunList": _list_of("FailedRun"),
	"Tool": _catalogue_item(),
	"Skill": _catalogue_item(),
	"McpServer": _catalogue_item(),
	"Provider": _catalogue_item(),
	"Gateway": _catalogue_item(),
	"Flow": _catalogue_item(),
	"Procedure": _catalogue_item(),
	"FailedRun": _catalogue_item(),
	"MonitoringHealth": _catalogue_item(),
	"CreateConversationRequest": {
		"type": "object",
		"required": ["agent_id"],
		"properties": {"agent_id": {"type": "string"}, "title": {"type": "string"}},
	},
	"CreateResponseRequest": {
		"type": "object",
		"required": ["agent_id", "input"],
		"properties": {
			"agent_id": {"type": "string"},
			"input": {"type": "string"},
			"conversation_id": {"type": "string"},
			"stream": {"type": "boolean", "default": False},
		},
	},
}

SCHEMAS.update(_decision_schemas())
SCHEMAS.update(
	{
		"DecisionCallList": _list_of("DecisionCall"),
		"DecisionPolicyList": _list_of("DecisionPolicy"),
		"DecisionPolicyVersionList": {
			"type": "object",
			"properties": {"items": {"type": "array", "items": {"$ref": "#/components/schemas/DecisionPolicyVersion"}}},
		},
		"DecisionModelList": {
			"type": "object",
			"properties": {"items": {"type": "array", "items": {"$ref": "#/components/schemas/DecisionModel"}}},
		},
		"DecisionStats": _OBJECT,
	}
)

_ERROR_RESPONSES = {
	"400": "The request was invalid (validation_error), including a body that is not valid JSON.",
	"401": "Authentication required.",
	"403": "The credential lacks the required scope or agent access.",
	"404": "The resource was not found.",
	"429": "Rate limit exceeded; see the Retry-After header.",
}


_IDEMPOTENT_PATHS = ("/decisions/run", "/config/apply", "/runs/{run_id}/resume")
_DECISION_ERROR_RESPONSES = {
	"409": "idempotency_conflict: the Idempotency-Key was used with a different request.",
	"413": "payload_too_large: the body is over 1 MiB.",
	"415": "unsupported_media_type: the body must be sent as application/json.",
	"422": "invalid_request: the body failed validation; decision_failed: the decision ran but could not be completed.",
	"502": "deployment_unavailable: the decision deployment failed; error.details carries decision_call and, when the provider replied, a sanitised provider_error.",
	"503": "decision_runtime_disabled: the kill switch is off.",
}


def _ref(name: str) -> dict:
	return {"$ref": f"#/components/schemas/{name}"}


def _response_schema(route: Route) -> dict:
	if route.raw_response:
		return _ref(route.response_schema) if route.response_schema else _OBJECT
	data = _ref(route.response_schema) if route.response_schema else _OBJECT
	return {
		"type": "object",
		"required": ["data", "request_id"],
		"properties": {"data": data, "request_id": {"type": "string"}, "meta": _ref("Meta")},
	}


def _operation(route: Route) -> dict:
	params = [
		{"name": p, "in": "path", "required": True, "schema": {"type": "string"}}
		for p in route.path_params
	] + [
		{"name": q, "in": "query", "required": False, "schema": {"type": "string"}}
		for q in route.query_params
	]
	ok_content = {"application/json": {"schema": _response_schema(route)}}
	if route.streaming_variant:
		ok_content["text/event-stream"] = {"schema": {"type": "string"}}
	responses = {"200": {"description": "Success.", "content": ok_content}}
	if route.path in _IDEMPOTENT_PATHS:  # routes that honour Idempotency-Key (huf.api.idempotency)
		responses["200"]["headers"] = {
			"Idempotent-Replayed": {
				"description": "`true` when the response replays an earlier request with the same Idempotency-Key.",
				"schema": {"type": "string", "enum": ["true"]},
			}
		}
	for status, description in _ERROR_RESPONSES.items():
		if status in ("401", "403") and not route.requires_auth:
			continue
		if status == "404" and not route.path_params:
			continue
		responses[status] = {
			"description": description,
			"content": {"application/json": {"schema": _ref("ErrorEnvelope")}},
		}

	extra = dict(_DECISION_ERROR_RESPONSES) if "decisions" in route.tags else {}
	if route.path in _IDEMPOTENT_PATHS:
		extra["409"] = _DECISION_ERROR_RESPONSES["409"]
	for status, description in extra.items():
		responses[status] = {"description": description, "content": {"application/json": {"schema": _ref("ErrorEnvelope")}}}

	op = {
		"operationId": route.operation_id,
		"summary": route.summary,
		"tags": list(route.tags),
		"responses": responses,
		"security": [{"ApiKeyAuth": []}, {"SessionAuth": []}] if route.requires_auth else [],
	}
	if route.scope:
		op["x-huf-scope"] = route.scope
	if params:
		op["parameters"] = params
	if route.request_schema:
		op["requestBody"] = {
			"required": True,
			"content": {"application/json": {"schema": _ref(route.request_schema)}},
		}
	return op


def get_openapi_spec() -> dict:
	"""Return the OpenAPI 3.1 document generated from the route registry."""
	paths: dict[str, dict] = {}
	for route in ROUTES:
		paths.setdefault(f"{API_PREFIX}{route.path}", {})[route.method.lower()] = _operation(route)

	return {
		"openapi": OPENAPI_VERSION,
		"info": {
			"title": "Huf Developer API",
			"version": "v1",
			"description": "Public developer API for Huf. Responses use a `{data, request_id, meta}` "
			"envelope; errors use `{error: {code, message, request_id, details?}}`.",
		},
		"servers": [{"url": "/"}],
		"paths": paths,
		"components": {
			"schemas": copy.deepcopy(SCHEMAS),
			"securitySchemes": {
				"ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-Huf-Api-Key"},
				"SessionAuth": {"type": "apiKey", "in": "cookie", "name": "sid"},
			},
			"x-huf-scopes": sorted(ALLOWED_SCOPES),
		},
	}
