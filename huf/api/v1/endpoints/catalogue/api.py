"""Route handlers for the catalogue endpoints (thin wrappers over `_common`)."""

from __future__ import annotations

from huf.api.v1.context import RequestContext
from huf.api.v1.endpoints.catalogue import resources as r
from huf.api.v1.endpoints.catalogue._common import get_resource, list_resource
from huf.api.v1.endpoints.catalogue.monitoring import handle_failed_runs, handle_health


def _lister(res):
	def handler(context: RequestContext) -> dict:
		return list_resource(context, res)

	return handler


def _getter(res):
	def handler(context: RequestContext, resource_id: str) -> dict:
		return get_resource(context, res, resource_id)

	return handler


handle_list_tools, handle_get_tool = _lister(r.TOOLS), _getter(r.TOOLS)
handle_list_skills, handle_get_skill = _lister(r.SKILLS), _getter(r.SKILLS)
handle_list_mcp_servers, handle_get_mcp_server = _lister(r.MCP_SERVERS), _getter(r.MCP_SERVERS)
handle_list_providers, handle_get_provider = _lister(r.PROVIDERS), _getter(r.PROVIDERS)
handle_list_gateways, handle_get_gateway = _lister(r.GATEWAYS), _getter(r.GATEWAYS)
handle_list_flows, handle_get_flow = _lister(r.FLOWS), _getter(r.FLOWS)
handle_list_procedures, handle_get_procedure = _lister(r.PROCEDURES), _getter(r.PROCEDURES)
