# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Routes added through the ``huf_api_v1_routes`` hook: validation, central scope check, routing and OpenAPI."""

from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from huf.api.v1 import extensions, registry
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import AuthorizationError
from huf.api.v1.openapi import get_openapi_spec

Route = registry.Route


def _handler(context, **params):
	return {"ok": True, **params}


def _ctx(scopes=None):
	return RequestContext(user="Administrator", auth_mode=AuthMode.API_KEY if scopes is not None else AuthMode.SESSION,
		credential_scopes=scopes)


class TestExtensionRoutes(IntegrationTestCase):
	def setUp(self):
		extensions.clear_cache()
		self.addCleanup(extensions.clear_cache)

	def _plugin(self, *routes):
		plugin = SimpleNamespace(api_v1_routes=lambda: routes)
		for p in (
			patch.object(extensions, "_hook_paths", return_value=("test.plugin",)),
			patch("huf.ai.channels.templates.lookup.resolve_plugin", return_value=plugin),
		):
			p.start()
			self.addCleanup(p.stop)

	def test_only_valid_routes_are_added(self):
		good = Route("GET", "/x-ext/{item}", "getXExt", "x", _handler, scope="templates:read")
		self._plugin(
			good,
			Route("GET", "/x-ext/{item}/a", "openXExt", "x", _handler, requires_auth=False, scope="templates:read"),
			Route("GET", "/x-ext/{item}/b", "exemptXExt", "x", _handler, scope_exempt=True, scope="templates:read"),
			Route("GET", "/x-ext/{item}/c", "badScopeXExt", "x", _handler, scope="not:a-scope"),
			Route("GET", "/x-ext/{item}/d", "noScopeXExt", "x", _handler),
			Route("GET", "/ping", "pingAgain", "x", _handler, scope="templates:read"),
			Route("GET", "/x-ext/{item}/e", "getAgent", "x", _handler, scope="templates:read"),
			Route("GET", "/x-ext/{other}", "dupXExt", "x", _handler, scope="templates:read"),
			"not a route",
		)
		added = extensions.extension_routes(registry.ROUTES)
		self.assertEqual([r.operation_id for r in added], ["getXExt"])
		self.assertEqual(registry.match("ping")[0].operation_id, "ping")  # core always wins

	def test_scope_is_checked_before_the_handler(self):
		self._plugin(Route("POST", "/x-ext/{item}", "postXExt", "x", _handler, scope="templates:write"))
		route, params = registry.match("x-ext/abc", "POST")
		self.assertEqual(params, {"item": "abc"})
		self.assertEqual(route.resolve_handler()(_ctx(["templates:write"]), **params), {"ok": True, "item": "abc"})
		self.assertEqual(route.resolve_handler()(_ctx(), **params)["item"], "abc")  # session: capability checks only
		with self.assertRaises(AuthorizationError):
			route.resolve_handler()(_ctx(["templates:read"]), **params)

	def test_a_broken_plugin_is_skipped(self):
		for p in (
			patch.object(extensions, "_hook_paths", return_value=("test.broken",)),
			patch("huf.ai.channels.templates.lookup.resolve_plugin", side_effect=ImportError("nope")),
		):
			p.start()
			self.addCleanup(p.stop)
		self.assertEqual(extensions.extension_routes(registry.ROUTES), ())
		self.assertEqual(registry.match("ping")[0].operation_id, "ping")

	def test_huf_template_routes_are_registered_and_documented(self):
		ops = {r.operation_id: r for r in registry.all_routes()}
		expected = {
			"listGatewayTemplates": ("GET", "templates:read"), "createGatewayTemplate": ("POST", "templates:write"),
			"getGatewayTemplate": ("GET", "templates:read"), "editGatewayTemplate": ("POST", "templates:write"),
			"deleteGatewayTemplate": ("POST", "templates:write"), "getGatewayTemplateStatus": ("GET", "templates:read"),
		}
		for op, (method, scope) in expected.items():
			self.assertEqual((ops[op].method, ops[op].scope), (method, scope), op)
		self.assertEqual(registry.match("gateways/g1/templates/hello", "POST")[0].operation_id, "editGatewayTemplate")
		self.assertEqual(registry.match("gateways/g1/templates/hello", "GET")[0].operation_id, "getGatewayTemplate")
		paths = get_openapi_spec()["paths"]
		item = paths["/huf/api/v1/gateways/{gateway}/templates/{name}"]
		self.assertEqual(item["get"]["x-huf-scope"], "templates:read")
		self.assertEqual(item["post"]["requestBody"]["content"]["application/json"]["schema"]["type"], "object")
		self.assertIn("templates:write", get_openapi_spec()["components"]["x-huf-scopes"])

	def test_inline_route_schemas_are_written_in_place(self):
		body = get_openapi_spec()["paths"]["/huf/api/v1/gateways/{gateway}/clock/advance"]["post"]["requestBody"]
		self.assertEqual(body["content"]["application/json"]["schema"]["required"], ["seconds"])
