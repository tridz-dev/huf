"""``/huf/api/v1/gateways/{gateway}/templates...``: a gateway's message templates over REST (``huf_api_v1_routes``).

Frappe serves website paths for GET, HEAD and POST only, so an edit is ``POST .../templates/{name}`` and a delete is
``POST .../templates/{name}/delete``.
"""

from __future__ import annotations

_H = "huf.ai.whatsapp.template_access.handlers:"

_PARAMS = {
	"type": "object",
	"properties": {
		"body": {"type": "array", "items": {"type": "object"}},
		"header": {"type": ["object", "null"]},
		"buttons": {"type": "array", "items": {"type": "object"}},
		"carousel": {"type": "boolean"},
	},
}

TEMPLATE = {
	"type": "object",
	"description": "A template in the channel-neutral shape of the template lookup.",
	"properties": {
		"provider": {"type": "string", "description": "Which store holds it, e.g. whatsapp_bridge or whatsapp_direct."},
		"channel": {"type": "string"},
		"gateway": {"type": "string"},
		"name": {"type": "string"},
		"language": {"type": "string"},
		"ref": {"type": "string", "description": "The store's own record id."},
		"status": {"type": "string", "description": "Meta's review status, e.g. APPROVED, PENDING, REJECTED, PAUSED."},
		"category": {"type": "string"},
		"blocked": {"type": "boolean", "description": "A later status event contradicts the status: a send is refused."},
		"body": {"type": "string"},
		"parameter_format": {"type": "string", "enum": ["POSITIONAL", "NAMED"]},
		"parameters": _PARAMS,
		"extra": {"type": "object"},
	},
}

TEMPLATE_LIST = {
	"type": "object",
	"properties": {"gateway": {"type": "string"}, "templates": {"type": "array", "items": TEMPLATE}},
}

STATUS = {
	"type": "object",
	"properties": {
		"gateway": {"type": "string"},
		"name": {"type": "string"},
		"language": {"type": "string"},
		"status": {"type": "string"},
		"category": {"type": "string"},
		"blocked": {"type": "boolean"},
		"rejected_reason": {"type": "string"},
		"quality_score": {"type": "string"},
		"refreshed": {"type": "boolean"},
	},
}

WRITE_REQUEST = {
	"type": "object",
	"description": "The template definition, the same keys as the WhatsApp template create call (template_name, "
	"category, language_code, body, header, footer, buttons, samples), or library_template_name for Meta's library.",
	"properties": {
		"template_name": {"type": "string"},
		"language_code": {"type": "string"},
		"category": {"type": "string", "enum": ["UTILITY", "MARKETING", "AUTHENTICATION"]},
		"body": {"type": "string"},
		"acknowledge_shared": {"type": "boolean", "description": "Edit or delete a template several solutions use."},
	},
	"additionalProperties": True,
}

DELETE_REQUEST = {
	"type": "object",
	"properties": {"language": {"type": "string"}, "acknowledge_shared": {"type": "boolean"}},
}

WRITE_RESULT = {"type": "object", "properties": {"success": {"type": "boolean"}}, "additionalProperties": True}


def api_v1_routes() -> tuple:
	from huf.api.v1.registry import Route

	base = "/gateways/{gateway}/templates"
	tags = ("templates",)
	return (
		Route("GET", base, "listGatewayTemplates", "List a gateway's message templates (every store that holds them)",
			_H + "handle_list", scope="templates:read", tags=tags, query_params=("status", "name"),
			response_schema=TEMPLATE_LIST),
		Route("POST", base, "createGatewayTemplate", "Create a template at Meta for the gateway and record it",
			_H + "handle_create", scope="templates:write", tags=tags, request_schema=WRITE_REQUEST,
			response_schema=WRITE_RESULT),
		Route("GET", base + "/{name}", "getGatewayTemplate", "One template with what a send has to fill",
			_H + "handle_get", scope="templates:read", tags=tags, query_params=("language",), response_schema=TEMPLATE),
		Route("POST", base + "/{name}", "editGatewayTemplate",
			"Send a changed definition of a template (full definition; it goes back to review)",
			_H + "handle_edit", scope="templates:write", tags=tags, request_schema=WRITE_REQUEST,
			response_schema=WRITE_RESULT),
		Route("POST", base + "/{name}/delete", "deleteGatewayTemplate", "Delete one language of a template at Meta and in Huf",
			_H + "handle_delete", scope="templates:write", tags=tags, request_schema=DELETE_REQUEST,
			response_schema=WRITE_RESULT),
		Route("GET", base + "/{name}/status", "getGatewayTemplateStatus",
			"A template's review status; refresh=1 reads it from Meta first",
			_H + "handle_status", scope="templates:read", tags=tags, query_params=("language", "refresh"),
			response_schema=STATUS),
	)
