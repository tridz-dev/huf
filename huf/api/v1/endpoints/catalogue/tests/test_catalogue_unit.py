"""Bench-less unit tests for the catalogue shapes, paging and route wiring."""

import pytest

from huf.api.v1 import registry
from huf.api.v1.endpoints.catalogue import _common, resources
from huf.api.v1.errors import ValidationError
from huf.api.v1.scopes import ALLOWED_SCOPES

ALL_RESOURCES = [
	resources.TOOLS,
	resources.SKILLS,
	resources.MCP_SERVERS,
	resources.PROVIDERS,
	resources.GATEWAYS,
	resources.FLOWS,
	resources.PROCEDURES,
]
SECRET_FIELDS = {
	"api_key",
	"auth_header_value",
	"oauth_client_secret",
	"oauth_access_token",
	"oauth_refresh_token",
	"instructions",
	"definition_json",
	"function_definition",
	"http_operation_def",
	"seed_snapshot",
	"prompt",
}


def test_parse_paging_defaults_and_cap():
	assert _common.parse_paging({}) == (_common.DEFAULT_PAGE_LENGTH, 0)
	assert _common.parse_paging({"limit": "9999", "offset": "5"}) == (_common.MAX_PAGE_LENGTH, 5)


@pytest.mark.parametrize("form", [{"limit": "0"}, {"limit": "x"}, {"offset": "-1"}, {"offset": "1.5"}])
def test_parse_paging_rejects_bad_values(form):
	with pytest.raises(ValidationError):
		_common.parse_paging(form)


def test_page_envelope_cursor():
	assert _common.page_envelope([1], 1, 0, True)["next_cursor"] == "1"
	assert _common.page_envelope([], 1, 4, False)["next_cursor"] is None


def test_sanitize_url_strips_credentials_and_query():
	assert _common.sanitize_url("https://u:p@mcp.example.com:8443/sse?token=abc#x") == (
		"https://mcp.example.com:8443/sse"
	)
	assert _common.sanitize_url(None) is None
	assert _common.sanitize_url("") == ""


def test_parse_json_is_tolerant():
	assert _common.parse_json('{"a": 1}') == {"a": 1}
	assert _common.parse_json("not json") is None
	assert _common.parse_json(None) is None
	assert _common.parse_json({"a": 1}) == {"a": 1}


@pytest.mark.parametrize("res", ALL_RESOURCES, ids=lambda r: r.doctype)
def test_allow_lists_exclude_secret_and_prompt_fields(res):
	assert not (set(res.list_fields) | set(res.detail_fields)) & SECRET_FIELDS
	assert res.scope in ALLOWED_SCOPES


def test_provider_shape_exposes_only_has_api_key():
	row = _common.frappe._dict(
		name="P1",
		provider_name="OpenAI",
		provider_brand="openai",
		is_local_llm=0,
		api_base_url="https://u:p@api.example.com/v1?k=secret",
		timeout_seconds=30,
		has_api_key=True,
		api_key="sk-LEAK",
	)
	shape = resources._provider(row)
	assert shape["has_api_key"] is True
	assert "sk-LEAK" not in str(shape) and "secret" not in str(shape)
	assert "api_key" not in shape


def test_mcp_shape_masks_credentials():
	row = _common.frappe._dict(
		name="M1",
		server_name="m",
		description="",
		enabled=1,
		transport_type="sse",
		server_url="https://h.example.com/sse?token=TOP",
		tool_namespace="",
		auth_type="Header",
		oauth_status="",
		has_credentials=True,
		last_sync=None,
		auth_header_value="TOPSECRET",
	)
	shape = resources._mcp(row)
	assert "TOP" not in str(shape)
	assert shape["has_credentials"] is True


def test_tool_detail_parses_params():
	row = _common.frappe._dict(params='{"x": 1}')
	assert resources.TOOLS.detail_shape(row) == {"parameters": {"x": 1}}


def _catalogue_routes():
	return [r for r in registry.ROUTES if r.tags and r.tags[0] in ("catalogue", "monitoring")]


def test_catalogue_routes_are_get_only_and_scoped():
	routes = _catalogue_routes()
	assert len(routes) == 7 * 2 + 2
	for r in routes:
		assert r.method == "GET"
		assert r.requires_auth and r.scope in ALLOWED_SCOPES


def test_catalogue_routes_resolve():
	for path, op in [
		("tools", "listTools"),
		("tools/t1", "getTool"),
		("mcp-servers", "listMcpServers"),
		("mcp-servers/m1", "getMcpServer"),
		("flows/f1", "getFlow"),
		("procedures/p1", "getProcedure"),
		("gateways", "listGateways"),
		("providers/x", "getProvider"),
		("skills", "listSkills"),
		("monitoring/health", "getMonitoringHealth"),
		("monitoring/failed-runs", "listFailedRuns"),
	]:
		assert registry.match(path, "GET")[0].operation_id == op


def test_no_mutating_catalogue_route_exists():
	for r in _catalogue_routes():
		assert registry.match(r.path.replace("{", "x").replace("}", ""), "POST")[0].method == "GET"


def test_every_catalogue_handler_resolves():
	for r in _catalogue_routes():
		assert callable(r.resolve_handler())
