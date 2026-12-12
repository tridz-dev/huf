"""Tests for the typed HTTP Operation tool runtime (T08-PR2).

Unit tests are pure; integration tests need a bench:
bench --site <site> run-tests --app huf --module huf.ai.tools.tests.test_http_operation
"""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.tools import http_operation as ho
from huf.ai.tools.registry import PermissionAwareToolRegistry
from huf.ai.tools.types import MUTATING_TOOL_TYPES

DEF = {
	"input_schema": {
		"type": "object",
		"properties": {
			"petId": {"type": "string"},
			"limit": {"type": "integer"},
			"X-Trace": {"type": "string"},
			"body": {"type": "object", "properties": {"name": {"type": "string"}}},
		},
		"required": ["petId"],
	},
	"parameters": {
		"petId": {"in": "path"},
		"limit": {"in": "query"},
		"X-Trace": {"in": "header"},
	},
	"body": {"content_type": "application/json", "arg": "body"},
}


def _doc(**kw):
	values = {
		"name": "pet_op", "tool_type": "Integrations", "types": "HTTP Operation", "http_method": "POST", "base_url": "https://api.example.com/v1/",
		"http_path_template": "/pets/{petId}", "http_operation_def": json.dumps(DEF), "http_headers": [],
		"auth_profile": None, "allowed_for_guest": 0,
	}
	values.update(kw)
	return SimpleNamespace(**values)


class TestBuildRequest(unittest.TestCase):
	def test_splits_args_and_templates_path(self):
		req = ho.build_request(_doc(), {"petId": "a b", "limit": 3, "X-Trace": "t1", "body": {"name": {"x": [1]}}})
		self.assertEqual(req["url"], "https://api.example.com/v1/pets/a%20b")
		self.assertEqual(req["params"], {"limit": "3"})
		self.assertEqual(req["headers"], {"X-Trace": "t1"})
		self.assertEqual(req["json_data"], {"name": {"x": [1]}})
		self.assertEqual(req["method"], "POST")

	def test_path_traversal_and_slash_rejected(self):
		for bad in ("../admin", "a/b", "..", ".", "", "a\\b"):
			with self.assertRaises(ho.HTTPOperationError, msg=bad):
				ho.build_request(_doc(), {"petId": bad})

	def test_percent_is_encoded_not_decoded(self):
		req = ho.build_request(_doc(), {"petId": "%2e%2e"})
		self.assertTrue(req["url"].endswith("/pets/%252e%252e"))

	def test_missing_required(self):
		with self.assertRaises(ho.HTTPOperationError):
			ho.build_request(_doc(), {})

	def test_unknown_and_run_context_args_ignored(self):
		req = ho.build_request(_doc(), {"petId": "1", "conversation_id": "c", "url": "https://evil.test", "tool_name": "x"})
		self.assertEqual(req["url"], "https://api.example.com/v1/pets/1")
		self.assertEqual(req["params"], {})

	def test_none_optional_skipped_and_list_query(self):
		d = json.loads(json.dumps(DEF))
		d["parameters"]["tags"] = {"in": "query"}
		req = ho.build_request(_doc(http_operation_def=json.dumps(d)), {"petId": "1", "limit": None, "tags": ["a", True]})
		self.assertEqual(req["params"], {"tags": ["a", "true"]})

	def test_header_crlf_rejected(self):
		with self.assertRaises(ho.HTTPOperationError):
			ho.build_request(_doc(), {"petId": "1", "X-Trace": "a\r\nX-Evil: 1"})

	def test_header_cannot_override_tool_header(self):
		d = json.loads(json.dumps(DEF))
		d["parameters"]["X-Trace"] = {"in": "header", "name": "X-Tenant"}
		tool = _doc(http_operation_def=json.dumps(d), http_headers=[SimpleNamespace(key="x-tenant")])
		with self.assertRaises(ho.HTTPOperationError):
			ho.build_request(tool, {"petId": "1", "X-Trace": "v"})

	def test_form_body(self):
		d = {**DEF, "body": {"content_type": "application/x-www-form-urlencoded", "arg": "body"}}
		req = ho.build_request(_doc(http_operation_def=json.dumps(d)), {"petId": "1", "body": {"a": 1}})
		self.assertEqual(req["data"], {"a": "1"})
		self.assertIsNone(req["json_data"])


class TestDefinitionValidation(unittest.TestCase):
	def test_rejects_unknown_keys_and_secrets(self):
		for bad in ({"headers": {"Authorization": "x"}}, {"auth": "Bearer s"}, {"parameters": {"a": {"in": "path", "value": "s"}}}):
			with self.assertRaises(ho.HTTPOperationError):
				ho.parse_definition(bad)

	def test_rejects_auth_header_param(self):
		for name in ("Authorization", "x-api-key", "Cookie", "Host"):
			with self.assertRaises(ho.HTTPOperationError):
				ho.parse_definition({"parameters": {"h": {"in": "header", "name": name}}})

	def test_bad_templates(self):
		for tpl in ("pets", "//evil.com/x", "/a?b=1", "/a/../b", "/a#x", "/{unknown}"):
			with self.assertRaises(ho.HTTPOperationError, msg=tpl):
				ho.validate_tool(_doc(http_path_template=tpl))

	def test_bad_method_and_base_url(self):
		with self.assertRaises(ho.HTTPOperationError):
			ho.validate_tool(_doc(http_method="TRACE"))
		with self.assertRaises(ho.HTTPOperationError):
			ho.validate_tool(_doc(base_url="ftp://x"))

	def test_unsupported_body_type(self):
		with self.assertRaises(ho.HTTPOperationError):
			ho.parse_definition({"body": {"content_type": "multipart/form-data", "arg": "b"}})

	def test_schema_is_exposed_verbatim(self):
		self.assertEqual(ho.tool_input_schema(_doc()), DEF["input_schema"])


class TestShapeResponse(unittest.TestCase):
	D = {"response": {}}

	def test_oversize_truncated(self):
		raw = {"success": True, "status_code": 200, "data": "x" * (ho.HTTP_OPERATION_MAX_RESULT_CHARS + 10)}
		out = ho.shape_response(raw, self.D)
		self.assertTrue(out["truncated"])
		self.assertTrue(out["data"].endswith("[truncated]"))

	def test_non_2xx_structured_error_without_headers(self):
		out = ho.shape_response({"success": True, "status_code": 404, "data": {"m": 1}, "headers": {"Set-Cookie": "s"}}, self.D)
		self.assertFalse(out["success"])
		self.assertEqual(out["error"], "HTTP 404")
		self.assertNotIn("headers", out)

	def test_transport_error_passthrough_and_data_path(self):
		self.assertFalse(ho.shape_response({"success": False, "error": "Response too large"}, self.D)["success"])
		out = ho.shape_response({"success": True, "status_code": 200, "data": {"a": {"b": [1]}}}, {"response": {"data_path": "a.b"}})
		self.assertEqual(out["data"], [1])


class TestGates(unittest.TestCase):
	def test_always_mutating(self):
		self.assertIn("HTTP Operation", MUTATING_TOOL_TYPES)

	def test_flag_gate_registry_helper(self):
		with patch.object(ho.frappe, "conf", {}):
			self.assertFalse(ho.http_operation_allowed(_doc()))
			self.assertTrue(ho.http_operation_allowed(SimpleNamespace(types="GET")))
		with patch.object(ho.frappe, "conf", {ho.FLAG: 1}):
			self.assertTrue(ho.http_operation_allowed(_doc()))

	def test_invoke_refused_when_flag_off(self):
		with patch.object(ho.frappe, "conf", {}):
			out = ho.invoke_http_operation("pet_op", petId="1")
		self.assertTrue(out["denied"])

	def test_read_only_flag_blocks_http_operation(self):
		tool = SimpleNamespace(types="HTTP Operation", is_read_only=1, required_roles="", is_outbound=0,
			allowed_for_guest=0, reference_doctype=None)
		self.assertFalse(PermissionAwareToolRegistry._can_use_tool(tool, "Administrator"))


class TestHTTPOperationIntegration(unittest.TestCase):
	TOOL = "t08_pr2_pet_op"

	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		frappe.conf[ho.FLAG] = 1
		if frappe.db.exists("Agent Tool Function", cls.TOOL):
			frappe.delete_doc("Agent Tool Function", cls.TOOL, force=True)
		cls.doc = frappe.get_doc({
			"doctype": "Agent Tool Function", "tool_name": cls.TOOL, "description": "Get a pet",
			"tool_type": "Integrations", "types": "HTTP Operation", "http_method": "GET", "base_url": "https://api.example.com/v1",
			"http_path_template": "/pets/{petId}",
			"http_operation_def": json.dumps({**DEF, "body": None}),
		}).insert()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.delete_doc("Agent Tool Function", cls.TOOL, force=True)
		frappe.conf.pop(ho.FLAG, None)
		frappe.db.rollback()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.conf[ho.FLAG] = 1

	def test_params_equal_input_schema(self):
		self.assertEqual(json.loads(self.doc.params), DEF["input_schema"])

	def test_invalid_definition_rejected_on_save(self):
		bad = frappe.get_doc({
			"doctype": "Agent Tool Function", "tool_name": "t08_pr2_bad", "description": "x", "tool_type": "Integrations", "types": "HTTP Operation",
			"http_method": "GET", "base_url": "https://api.example.com", "http_path_template": "/a",
			"http_operation_def": json.dumps({"headers": {"Authorization": "s"}}),
		})
		self.assertRaises(frappe.ValidationError, bad.insert)

	def test_executes_through_transport_with_pinned_host(self):
		resp = SimpleNamespace(status_code=200, headers={}, iter_content=lambda chunk_size: [b'{"id": 7}'], close=lambda: None)
		with patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)), \
			patch("huf.ai.http_handler._send", return_value=resp) as send:
			out = ho.invoke_http_operation(self.TOOL, petId="7", limit=2, url="https://evil.test/")
		self.assertTrue(out["success"], out)
		self.assertEqual(out["data"], {"id": 7})
		self.assertEqual(send.call_args.args[1], "https://api.example.com/v1/pets/7")
		self.assertEqual(send.call_args.kwargs["params"], {"limit": "2"})

	def test_ssrf_to_loopback_blocked(self):
		frappe.db.set_value("Agent Tool Function", self.TOOL, "base_url", "http://127.0.0.1:8000")
		try:
			frappe.clear_document_cache("Agent Tool Function", self.TOOL)
			out = ho.invoke_http_operation(self.TOOL, petId="1")
		finally:
			frappe.db.set_value("Agent Tool Function", self.TOOL, "base_url", "https://api.example.com/v1")
			frappe.clear_document_cache("Agent Tool Function", self.TOOL)
		self.assertFalse(out["success"])

	def test_guest_blocked(self):
		frappe.set_user("Guest")
		out = ho.invoke_http_operation(self.TOOL, petId="1")
		self.assertFalse(out["success"])
		self.assertTrue(out.get("denied"))

	def test_registry_hides_tool_when_flag_off(self):
		agent = SimpleNamespace(agent_tool=[SimpleNamespace(tool=self.TOOL)])
		self.assertEqual([t.name for t in PermissionAwareToolRegistry.get_allowed_tools(agent, "Administrator")], [self.TOOL])
		frappe.conf[ho.FLAG] = 0
		self.assertEqual(PermissionAwareToolRegistry.get_allowed_tools(agent, "Administrator"), [])

	def test_guest_cannot_get_tool_from_registry(self):
		agent = SimpleNamespace(agent_tool=[SimpleNamespace(tool=self.TOOL)])
		self.assertEqual(PermissionAwareToolRegistry.get_allowed_tools(agent, "Guest"), [])

	def test_sdk_tool_schema_and_dispatch(self):
		from huf.ai.sdk_tools import create_agent_tools
		agent = frappe._dict(agent_tool=[frappe._dict(tool=self.TOOL)], name="x", agent_name="x")
		try:
			tools = create_agent_tools(agent)
		except Exception as e:  # agent shape is heavier than this test double
			self.skipTest(f"create_agent_tools needs a real agent: {e}")
		named = [t for t in tools if t.name == self.TOOL]
		self.assertTrue(named)
		self.assertEqual(named[0].params_json_schema["required"], ["petId"])
