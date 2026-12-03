"""Resource definitions (field allow-lists and public shapes) for the catalogue.

Secrets never leave this module: Password fields are not in any allow-list;
providers and MCP servers expose only `has_*` booleans, and URLs are
stripped of userinfo/query before they are returned.
"""

from __future__ import annotations

import frappe

from huf.api.v1.endpoints.catalogue._common import Resource, iso, parse_json, sanitize_url


def _password_presence(doctype: str, fieldname: str, names: list[str]) -> set[str]:
	"""Names of `doctype` rows that have a stored value for Password field `fieldname`.

	One query against `__Auth`; values are never selected.
	"""
	if not names:
		return set()
	auth = frappe.qb.Table("__Auth")
	rows = (
		frappe.qb.from_(auth)
		.select(auth.name)
		.where((auth.doctype == doctype) & (auth.fieldname == fieldname) & (auth.name.isin(names)))
		.run(as_dict=True)
	)
	return {r["name"] for r in rows}


# --- tools --------------------------------------------------------------------


def _tool(r) -> dict:
	return {
		"id": r.name,
		"name": r.tool_name,
		"description": r.description,
		"type": r.types,
		"tool_type": r.tool_type,
		"reference_doctype": r.reference_doctype,
		"is_read_only": bool(r.is_read_only),
		"requires_confirmation": bool(r.requires_confirmation),
		"allowed_for_guest": bool(r.allowed_for_guest),
		"source_app": r.source_app,
	}


TOOLS = Resource(
	doctype="Agent Tool Function",
	scope="tools:read",
	list_fields=(
		"tool_name",
		"description",
		"types",
		"tool_type",
		"reference_doctype",
		"is_read_only",
		"requires_confirmation",
		"allowed_for_guest",
		"source_app",
	),
	detail_fields=("params",),
	shape=_tool,
	detail_shape=lambda r: {"parameters": parse_json(r.params)},
	label_field="tool_name",
	filter_fields=("types", "tool_type"),
)


# --- skills -------------------------------------------------------------------


def _skill(r) -> dict:
	return {
		"id": r.name,
		"name": r.skill_name,
		"title": r.title,
		"description": r.description,
		"category": r.skill_category,
		"status": r.status,
		"source_type": r.source_type,
		"auto_load": bool(r.auto_load),
		"version": r.version,
		"author": r.author,
	}


SKILLS = Resource(
	doctype="Skill",
	scope="skills:read",
	list_fields=(
		"skill_name",
		"title",
		"description",
		"skill_category",
		"status",
		"source_type",
		"auto_load",
		"version",
		"author",
	),
	shape=_skill,
	label_field="title",
	filter_fields=("status", "skill_category", "source_type"),
)


# --- MCP servers --------------------------------------------------------------


def _enrich_mcp(rows) -> None:
	names = [r.name for r in rows]
	header = _password_presence("MCP Server", "auth_header_value", names)
	oauth = _password_presence("MCP Server", "oauth_access_token", names)
	for r in rows:
		r["has_credentials"] = r.name in header or r.name in oauth


def _mcp(r) -> dict:
	return {
		"id": r.name,
		"name": r.server_name,
		"description": r.description,
		"enabled": bool(r.enabled),
		"transport_type": r.transport_type,
		"server_url": sanitize_url(r.server_url),
		"tool_namespace": r.tool_namespace,
		"auth_type": r.auth_type,
		"oauth_status": r.oauth_status,
		"has_credentials": bool(r.get("has_credentials")),
		"last_sync": iso(r.last_sync),
	}


MCP_SERVERS = Resource(
	doctype="MCP Server",
	scope="mcp:read",
	list_fields=(
		"server_name",
		"description",
		"enabled",
		"transport_type",
		"server_url",
		"tool_namespace",
		"auth_type",
		"oauth_status",
		"last_sync",
	),
	detail_fields=("available_tools", "timeout_seconds"),
	shape=_mcp,
	detail_shape=lambda r: {
		"timeout_seconds": r.timeout_seconds,
		"available_tools": parse_json(r.available_tools),
	},
	enrich=_enrich_mcp,
	label_field="server_name",
	filter_fields=("enabled", "transport_type"),
)


# --- providers ----------------------------------------------------------------


def _enrich_provider(rows) -> None:
	with_key = _password_presence("AI Provider", "api_key", [r.name for r in rows])
	for r in rows:
		r["has_api_key"] = r.name in with_key


def _provider(r) -> dict:
	return {
		"id": r.name,
		"name": r.provider_name,
		"brand": r.provider_brand,
		"is_local": bool(r.is_local_llm),
		"api_base_url": sanitize_url(r.api_base_url),
		"timeout_seconds": r.timeout_seconds,
		"has_api_key": bool(r.get("has_api_key")),
	}


PROVIDERS = Resource(
	doctype="AI Provider",
	scope="providers:read",
	list_fields=("provider_name", "provider_brand", "is_local_llm", "api_base_url", "timeout_seconds"),
	shape=_provider,
	enrich=_enrich_provider,
	label_field="provider_name",
	filter_fields=("provider_brand",),
)


# --- gateways -----------------------------------------------------------------


def _gateway(r) -> dict:
	return {
		"id": r.name,
		"name": r.gateway_name,
		"provider": r.provider,
		"enabled": bool(r.is_enabled),
		"description": r.description,
		"default_target_type": r.default_target_type,
		"default_agent": r.default_agent,
	}


GATEWAYS = Resource(
	doctype="Gateway",
	scope="gateways:read",
	list_fields=(
		"gateway_name",
		"provider",
		"is_enabled",
		"description",
		"default_target_type",
		"default_agent",
	),
	shape=_gateway,
	label_field="gateway_name",
	filter_fields=("provider", "is_enabled"),
)


# --- flows --------------------------------------------------------------------


def _flow(r) -> dict:
	return {
		"id": r.name,
		"name": r.flow_name,
		"description": r.description,
		"category": r.category,
		"status": r.status,
		"version": r.version,
		"is_system": bool(r.is_system),
		"converted_procedure": r.converted_procedure,
		"updated_at": iso(r.updated_at),
	}


FLOWS = Resource(
	doctype="Flow Definition",
	scope="flows:read",
	list_fields=(
		"flow_name",
		"description",
		"category",
		"status",
		"version",
		"is_system",
		"converted_procedure",
		"updated_at",
	),
	shape=_flow,
	label_field="flow_name",
	filter_fields=("status", "category"),
)


# --- procedures ---------------------------------------------------------------


def _procedure(r) -> dict:
	return {
		"id": r.name,
		"name": r.procedure_name,
		"version": r.version,
		"status": r.status,
		"tier": r.tier,
		"is_read_only": bool(r.is_read_only),
		"contains_writes": bool(r.contains_writes),
		"contains_code": bool(r.contains_code),
		"approval_status": r.approval_status,
		"confidence": r.confidence,
		"updated_at": iso(r.updated_at),
	}


PROCEDURES = Resource(
	doctype="Agent Procedure",
	scope="procedures:read",
	list_fields=(
		"procedure_name",
		"version",
		"status",
		"tier",
		"is_read_only",
		"contains_writes",
		"contains_code",
		"approval_status",
		"confidence",
		"updated_at",
	),
	detail_fields=("input_schema", "output_schema"),
	shape=_procedure,
	detail_shape=lambda r: {
		"input_schema": parse_json(r.input_schema),
		"output_schema": parse_json(r.output_schema),
	},
	label_field="procedure_name",
	filter_fields=("status", "tier", "approval_status"),
)
