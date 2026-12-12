"""Tests for the OpenAPI import API (T08-PR5).

Pure unit tests run anywhere; the integration class needs a bench:
bench --site <site> run-tests --app huf --module huf.ai.openapi_import.tests.test_openapi_import_api
"""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.openapi_import import api
from huf.ai.openapi_import.normalize import parse_openapi

SPEC = {
	"openapi": "3.0.3",
	"info": {"title": "Pet Shop", "version": "7"},
	"servers": [{"url": "https://spec-says.example.net"}],
	"paths": {
		"/pets": {
			"get": {
				"operationId": "listpets",
				"parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer"}}],
				"responses": {"200": {"description": "ok"}},
			},
			"post": {
				"operationId": "createpet",
				"requestBody": {
					"required": True,
					"content": {"application/json": {"schema": {"type": "object", "properties": {"name": {"type": "string"}}}}},
				},
				"responses": {"201": {"description": "c"}},
			},
		},
		"/pets/{petId}": {
			"parameters": [{"name": "petId", "in": "path", "required": True, "schema": {"type": "string"}}],
			"get": {"operationId": "getpet", "responses": {"200": {"description": "ok"}}},
			"delete": {"operationId": "deletepet", "responses": {"204": {"description": "gone"}}},
		},
		"/session": {
			"get": {
				"operationId": "readsession",
				"parameters": [{"name": "sid", "in": "cookie", "schema": {"type": "string"}}],
				"responses": {"200": {"description": "ok"}},
			}
		},
		"/clash/{id}": {
			"get": {
				"operationId": "clash",
				"parameters": [
					{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
					{"name": "id", "in": "query", "schema": {"type": "string"}},
					{"name": "X-Trace", "in": "header", "schema": {"type": "string"}},
				],
				"responses": {"200": {"description": "ok"}},
			}
		},
	},
}


def _ops():
	return {o.operation_id: o for o in parse_openapi(json.dumps(SPEC))}


class TestOperationMapping(unittest.TestCase):
	def test_definition_splits_params_and_body(self):
		d = api._build_definition(_ops()["createpet"])
		self.assertEqual(d["body"], {"content_type": "application/json", "arg": "body"})
		self.assertIn("body", d["input_schema"]["required"])

	def test_path_and_query_name_clash_gets_unique_args(self):
		d = api._build_definition(_ops()["clash"])
		self.assertEqual(d["parameters"]["id"], {"in": "path"})
		other = [a for a, s in d["parameters"].items() if s["in"] == "query"]
		self.assertEqual(len(other), 1)
		self.assertNotEqual(other[0], "id")
		self.assertEqual(d["parameters"][other[0]]["name"], "id")
		self.assertEqual(d["parameters"]["X-Trace"], {"in": "header"})

	def test_definition_passes_runtime_validation(self):
		from huf.ai.tools import http_operation as ho

		for op in _ops().values():
			if api._unsupported_reasons(op):
				continue
			tool = SimpleNamespace(
				http_method=op.method, base_url="https://a.example.com", http_path_template=op.path,
				http_operation_def=json.dumps(api._build_definition(op)),
			)
			ho.validate_tool(tool)

	def test_cookie_param_marked_unsupported(self):
		self.assertTrue(any("cookie" in r for r in api._unsupported_reasons(_ops()["readsession"])))
		self.assertEqual(api._unsupported_reasons(_ops()["getpet"]), [])

	def test_reserved_header_and_bad_path_unsupported(self):
		op = _ops()["getpet"]
		op.params.append({"name": "Authorization", "in": "header", "required": False, "description": "", "schema": {}})
		self.assertTrue(any("reserved header" in r for r in api._unsupported_reasons(op)))
		op2 = _ops()["getpet"]
		op2.path = "/pets/../{petId}"
		self.assertTrue(api._unsupported_reasons(op2))

	def test_tool_data_has_safety_by_kind_and_provenance(self):
		ops = _ops()
		kw = {"base_url": "https://a.example.com", "auth_profile": None, "import_name": "OAI-1"}
		read = api._tool_data(ops["listpets"], "read", tool_name="x__listpets", **kw)
		self.assertEqual((read["is_read_only"], read["requires_confirmation"]), (1, 0))
		destructive = api._tool_data(ops["deletepet"], "destructive", tool_name="x__deletepet", **kw)
		self.assertEqual(destructive["required_roles"], "System Manager")
		self.assertEqual(destructive["source_app"], "openapi:OAI-1")
		self.assertEqual(destructive["source_file"], "deletepet")
		self.assertEqual(destructive["allowed_for_guest"], 0)
		self.assertNotIn("secret", json.dumps(destructive).lower())

	def test_snapshot_signature_has_no_descriptions(self):
		sig = api._signature(_ops()["createpet"], "write")
		self.assertEqual(sig["kind"], "write")
		self.assertNotIn("description", sig)

	def test_bad_inputs(self):
		with patch.object(api.frappe, "conf", {}):
			with self.assertRaises(frappe.ValidationError):
				api._check_base_url("ftp://x.example.com")
			with self.assertRaises(frappe.ValidationError):
				api._check_base_url("http://x.example.com")  # http needs the allow flag
			with self.assertRaises(frappe.ValidationError):
				api._check_base_url("https://user:pw@x.example.com")
			self.assertEqual(api._check_base_url("https://x.example.com/v1/"), "https://x.example.com/v1")
		with patch.object(api.frappe, "conf", {api.ALLOW_HTTP_FLAG: 1}):
			self.assertEqual(api._check_base_url("http://x.example.com"), "http://x.example.com")


def _resp(body=b'{"ok": true}', status=200):
	return SimpleNamespace(status_code=status, headers={}, iter_content=lambda chunk_size: [body], close=lambda: None)


class TestOpenAPIImportAPI(unittest.TestCase):
	SERVICE = "t08pr5"
	BASE = "https://api.example.com/v1"
	USER = "t08pr5.plain@example.com"

	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		frappe.conf[api.FLAG] = 1
		if not frappe.db.exists("User", cls.USER):
			frappe.get_doc({"doctype": "User", "email": cls.USER, "first_name": "Plain", "send_welcome_email": 0}).insert(
				ignore_permissions=True
			)
		cls._clean()

	@classmethod
	def _clean(cls):
		for name in frappe.get_all("Agent Tool Function", filters={"tool_name": ["like", f"{cls.SERVICE}__%"]}, pluck="name"):
			frappe.delete_doc("Agent Tool Function", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("OpenAPI Import", filters={"service": cls.SERVICE}, pluck="name"):
			frappe.delete_doc("OpenAPI Import", name, force=True, ignore_permissions=True)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		cls._clean()
		frappe.db.delete("User", {"name": cls.USER})
		frappe.conf.pop(api.FLAG, None)
		frappe.db.rollback()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.conf[api.FLAG] = 1
		self._clean()

	def _commit(self, ids=("listpets", "createpet", "deletepet"), **kw):
		args = {
			"selected_operation_ids": list(ids), "base_url": self.BASE, "spec_text": json.dumps(SPEC),
			"service": self.SERVICE, "title": "Pet Shop",
		}
		args.update(kw)
		return api.commit(**args)

	def _count_tools(self):
		return frappe.db.count("Agent Tool Function", {"tool_name": ["like", f"{self.SERVICE}__%"]})

	# --- gates
	def test_flag_off_denies_every_endpoint(self):
		frappe.conf.pop(api.FLAG, None)
		for fn, kwargs in (
			(api.preview, {"spec_text": json.dumps(SPEC)}),
			(self._commit, {}),
			(api.test_operation, {"tool": "x"}),
		):
			with self.assertRaises(frappe.PermissionError, msg=fn.__name__):
				fn(**kwargs)
		self.assertEqual(self._count_tools(), 0)

	def test_non_admin_denied_capability_allowed(self):
		frappe.set_user(self.USER)
		with self.assertRaises(frappe.PermissionError):
			api.preview(spec_text=json.dumps(SPEC))
		with self.assertRaises(frappe.PermissionError):
			self._commit()
		with patch("huf.permissions.has_capability", return_value=True):
			out = api.preview(spec_text=json.dumps(SPEC))
		self.assertTrue(out["operations"])

	def test_guest_denied(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			api.preview(spec_text=json.dumps(SPEC))

	# --- preview
	def test_preview_writes_nothing_and_classifies(self):
		before = (self._count_tools(), frappe.db.count("OpenAPI Import"))
		out = api.preview(spec_text=json.dumps(SPEC))
		self.assertEqual(before, (self._count_tools(), frappe.db.count("OpenAPI Import")))
		kinds = {o["operation_id"]: o["classification"] for o in out["operations"]}
		self.assertEqual(kinds["listpets"], "read")
		self.assertEqual(kinds["createpet"], "write")
		self.assertEqual(kinds["deletepet"], "destructive")
		self.assertEqual(len(out["spec_hash"]), 64)
		self.assertIn("https://spec-says.example.net", out["servers"])
		cookie = next(o for o in out["operations"] if o["operation_id"] == "readsession")
		self.assertTrue(cookie["unsupported"])

	def test_preview_rejects_garbage_and_oversize(self):
		for bad in ("not: [valid", "{}", "", None, "x" * (api.MAX_SPEC_BYTES + 1)):
			with self.assertRaises(frappe.ValidationError, msg=str(bad)[:20]):
				api.preview(spec_text=bad)
		with self.assertRaises(frappe.ValidationError):
			api.preview(source_type="Nope", spec_text="{}")

	def test_preview_url_fetch_is_ssrf_checked(self):
		with self.assertRaises(frappe.ValidationError):
			api.preview(source_type="URL", source_url="http://127.0.0.1:8000/spec.json")
		with patch("huf.ai.http_handler.resolve_public_ips", return_value=(None, "Blocked: private address")):
			with self.assertRaises(frappe.ValidationError):
				api.preview(source_type="URL", source_url="https://internal.example.com/spec.json")

	def test_preview_url_fetch_ok_and_size_capped(self):
		spec = json.dumps(SPEC).encode()
		with patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)), patch(
			"huf.ai.http_handler._send", return_value=_resp(spec)
		):
			out = api.preview(source_type="URL", source_url="https://specs.example.com/pets.json")
		self.assertTrue(out["operations"])
		big = SimpleNamespace(
			status_code=200, headers={"Content-Length": str(api.MAX_SPEC_BYTES + 1)}, iter_content=lambda chunk_size: [], close=lambda: None
		)
		with patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)), patch(
			"huf.ai.http_handler._send", return_value=big
		):
			with self.assertRaises(frappe.ValidationError):
				api.preview(source_type="URL", source_url="https://specs.example.com/pets.json")
		redirect = SimpleNamespace(status_code=302, headers={"Location": "http://127.0.0.1/"}, iter_content=lambda chunk_size: [], close=lambda: None)
		with patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)), patch(
			"huf.ai.http_handler._send", return_value=redirect
		):
			with self.assertRaises(frappe.ValidationError):
				api.preview(source_type="URL", source_url="https://specs.example.com/pets.json")

	# --- commit
	def test_commit_creates_tools_with_safety_and_provenance(self):
		out = self._commit()
		self.assertEqual(len(out["tools"]), 3)
		imp = frappe.get_doc("OpenAPI Import", out["import"])
		self.assertEqual((imp.status, imp.base_url, len(imp.created_tools)), ("Imported", self.BASE, 3))
		self.assertEqual(imp.spec_hash, out["spec_hash"])
		self.assertNotIn("secret", (imp.snapshot or "").lower())
		read = frappe.get_doc("Agent Tool Function", f"{self.SERVICE}__listpets")
		self.assertEqual((read.types, read.is_read_only, read.requires_confirmation), ("HTTP Operation", 1, 0))
		self.assertEqual(read.source_app, f"openapi:{imp.name}")
		self.assertEqual(read.source_file, "listpets")
		self.assertEqual(read.base_url, self.BASE)  # the spec's own server is not used
		self.assertFalse(read.allowed_for_guest)
		write = frappe.get_doc("Agent Tool Function", f"{self.SERVICE}__createpet")
		self.assertEqual((write.is_read_only, write.requires_confirmation), (0, 1))
		destructive = frappe.get_doc("Agent Tool Function", f"{self.SERVICE}__deletepet")
		self.assertEqual(destructive.required_roles, "System Manager")

	def test_commit_twice_is_idempotent(self):
		first = self._commit()
		second = self._commit(import_name=first["import"])
		self.assertEqual(self._count_tools(), 3)
		self.assertEqual(frappe.db.count("OpenAPI Import", {"service": self.SERVICE}), 1)
		self.assertFalse(any(t["created"] for t in second["tools"]))
		self.assertEqual(len(frappe.get_doc("OpenAPI Import", first["import"]).created_tools), 3)

	def test_recommit_preserves_admin_edits_and_never_loosens(self):
		first = self._commit()
		name = f"{self.SERVICE}__createpet"
		frappe.db.set_value("Agent Tool Function", name, "description", "Admin wording")
		frappe.db.set_value("Agent Tool Function", f"{self.SERVICE}__deletepet", "required_roles", "System Manager")
		self._commit(import_name=first["import"], overrides={"deletepet": "write"})
		self.assertEqual(frappe.db.get_value("Agent Tool Function", name, "description"), "Admin wording")
		doc = frappe.get_doc("Agent Tool Function", f"{self.SERVICE}__deletepet")
		self.assertEqual(doc.requires_confirmation, 1)

	def test_commit_subset_only_creates_selected(self):
		self._commit(ids=["listpets"])
		self.assertEqual(self._count_tools(), 1)

	def test_commit_unknown_unsupported_and_empty_selection(self):
		with self.assertRaises(frappe.ValidationError):
			self._commit(ids=["nope"])
		with self.assertRaises(frappe.ValidationError):
			self._commit(ids=[])
		out = self._commit(ids=["listpets", "readsession"])
		self.assertEqual([s["operation_id"] for s in out["skipped"]], ["readsession"])
		self.assertEqual(self._count_tools(), 1)

	def test_commit_rejects_tampered_hash_and_bad_base_url(self):
		with self.assertRaises(frappe.ValidationError):
			self._commit(expected_spec_hash="0" * 64)
		for bad in ("", "ftp://x.example.com", "http://x.example.com", "javascript:alert(1)"):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				self._commit(base_url=bad)
		self.assertEqual(self._count_tools(), 0)

	def test_commit_matching_hash_accepted(self):
		h = api.preview(spec_text=json.dumps(SPEC))["spec_hash"]
		self.assertTrue(self._commit(expected_spec_hash=h)["tools"])

	def test_name_collision_with_foreign_tool_rejected(self):
		frappe.get_doc({
			"doctype": "Agent Tool Function", "tool_name": f"{self.SERVICE}__listpets", "description": "mine",
			"tool_type": "Integrations", "types": "GET", "base_url": "https://x.example.com",
		}).insert()
		with self.assertRaises(frappe.ValidationError):
			self._commit()
		self.assertEqual(frappe.db.get_value("Agent Tool Function", f"{self.SERVICE}__listpets", "description"), "mine")

	def test_post_read_override_applies_only_with_explicit_override(self):
		spec = json.loads(json.dumps(SPEC))
		spec["paths"]["/pets/search"] = {"post": {"operationId": "search_pets", "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}}, "responses": {"200": {"description": "ok"}}}}
		out = api.preview(spec_text=json.dumps(spec))
		self.assertEqual(next(o for o in out["operations"] if o["operation_id"] == "search_pets")["classification"], "write")
		out = api.preview(spec_text=json.dumps(spec), overrides={"search_pets": "read"})
		self.assertEqual(next(o for o in out["operations"] if o["operation_id"] == "search_pets")["classification"], "read")
		# a destructive op can never be relaxed via override
		out = api.preview(spec_text=json.dumps(SPEC), overrides={"deletepet": "read"})
		self.assertEqual(next(o for o in out["operations"] if o["operation_id"] == "deletepet")["classification"], "destructive")

	def test_auth_profile_origin_must_match(self):
		name = "t08pr5-profile"
		if frappe.db.exists("HTTP Auth Profile", name):
			frappe.delete_doc("HTTP Auth Profile", name, force=True)
		frappe.get_doc({
			"doctype": "HTTP Auth Profile", "profile_name": name, "scheme": "Bearer",
			"base_url_origin": "https://other.example.com", "secret": "tok-123",
		}).insert()
		try:
			with self.assertRaises(frappe.ValidationError):
				self._commit(auth_profile=name)
			with self.assertRaises(frappe.ValidationError):
				self._commit(auth_profile="does-not-exist")
			frappe.db.set_value("HTTP Auth Profile", name, "base_url_origin", "https://api.example.com")
			out = self._commit(auth_profile=name)
			tool = frappe.get_doc("Agent Tool Function", out["tools"][0]["tool"])
			self.assertEqual(tool.auth_profile, name)
		finally:
			self._clean()
			frappe.delete_doc("HTTP Auth Profile", name, force=True)

	# --- test_operation
	def test_test_operation_runs_read_and_redacts_secret(self):
		name = "t08pr5-profile2"
		if frappe.db.exists("HTTP Auth Profile", name):
			frappe.delete_doc("HTTP Auth Profile", name, force=True)
		frappe.get_doc({
			"doctype": "HTTP Auth Profile", "profile_name": name, "scheme": "Bearer",
			"base_url_origin": "https://api.example.com", "secret": "tok-SUPERSECRET",
		}).insert()
		try:
			out = self._commit(ids=["listpets", "createpet"], auth_profile=name)
			tool = f"{self.SERVICE}__listpets"
			body = json.dumps({"echo": "tok-SUPERSECRET"}).encode()
			with patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)), patch(
				"huf.ai.http_handler._send", return_value=_resp(body)
			) as send:
				res = api.test_operation(tool, {"limit": 2})
			self.assertTrue(res["success"], res)
			self.assertNotIn("tok-SUPERSECRET", json.dumps(res))
			self.assertEqual(send.call_args.kwargs["timeout"], api.TEST_TIMEOUT_SECONDS)
			self.assertEqual(send.call_args.args[1], f"{self.BASE}/pets")
			self.assertTrue(out["import"])
		finally:
			self._clean()
			frappe.delete_doc("HTTP Auth Profile", name, force=True)

	def test_test_operation_requires_confirm_for_writes(self):
		self._commit()
		with patch("huf.ai.http_handler._send") as send:
			res = api.test_operation(f"{self.SERVICE}__createpet", {"body": {"name": "x"}})
			self.assertTrue(res["denied"] and res["requires_confirmation"])
			send.assert_not_called()
		with patch("huf.ai.http_handler.resolve_public_ips", return_value=(["93.184.216.34"], None)), patch(
			"huf.ai.http_handler._send", return_value=_resp(b"{}", 201)
		):
			res = api.test_operation(f"{self.SERVICE}__createpet", {"body": {"name": "x"}}, confirm=1)
		self.assertTrue(res["success"], res)

	def test_test_operation_rejects_foreign_tools_and_bad_args(self):
		self._commit()
		frappe.get_doc({
			"doctype": "Agent Tool Function", "tool_name": f"{self.SERVICE}__manual", "description": "m",
			"tool_type": "Integrations", "types": "GET", "base_url": "https://x.example.com",
		}).insert()
		with self.assertRaises(frappe.ValidationError):
			api.test_operation(f"{self.SERVICE}__manual")
		with self.assertRaises(frappe.ValidationError):
			api.test_operation("does-not-exist")
		res = api.test_operation(f"{self.SERVICE}__deletepet", {}, confirm=1)  # missing required petId
		self.assertFalse(res["success"])

	def test_test_operation_ssrf_blocked(self):
		self._commit(base_url="https://127.0.0.1")
		res = api.test_operation(f"{self.SERVICE}__listpets", {})
		self.assertFalse(res["success"])

	def test_test_operation_non_admin_denied(self):
		self._commit()
		frappe.set_user(self.USER)
		with self.assertRaises(frappe.PermissionError):
			api.test_operation(f"{self.SERVICE}__listpets", {})
