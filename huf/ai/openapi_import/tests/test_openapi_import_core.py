import json
import random
import unittest
from pathlib import Path

from huf.ai.openapi_import import OpenAPIImportError, parse_openapi
from huf.ai.openapi_import import parser as P
from huf.ai.openapi_import.schema_flatten import flatten_schema

FIX = Path(__file__).parent / "fixtures"


def load(name):
	return (FIX / name).read_text()


class TestPetstore(unittest.TestCase):
	def setUp(self):
		self.ops = {o.operation_id: o for o in parse_openapi(load("petstore.json"))}

	def test_operations_and_ids(self):
		self.assertEqual(len(self.ops), 4)
		self.assertIn("listpets", self.ops)
		self.assertIn("get_pets_petid", self.ops)  # deterministic fallback
		# "list pets" slugs to listpets-like collision -> unique suffix, no clash
		self.assertIn("list_pets", self.ops)

	def test_params_merged_and_servers_security(self):
		op = self.ops["listpets"]
		self.assertEqual(
			{(p["name"], p["in"]) for p in op.params}, {("X-Trace", "header"), ("limit", "query")}
		)
		self.assertEqual(op.servers, ["https://pets.example.com/v1"])
		self.assertEqual(op.security, [{"api_key": []}])
		self.assertEqual(op.response_schema["type"], "array")
		self.assertEqual(op.tags, ["pets"])

	def test_security_override_and_deprecated(self):
		op = self.ops["get_pets_petid"]
		self.assertEqual(op.security, [])
		self.assertTrue(op.deprecated)
		self.assertTrue(op.params[0]["required"])  # path always required

	def test_body_flatten(self):
		body = self.ops["createpet"].request_body
		self.assertEqual(body["content_type"], "application/json")
		params = {p["fieldname"]: p for p in flatten_schema(body["schema"])}
		self.assertTrue(params["name"]["required"])
		self.assertFalse(params["id"]["required"])
		self.assertEqual(params["status"]["options"], ["available", "sold"])
		self.assertEqual(params["id"]["type"], "integer")


class TestV31AndComposition(unittest.TestCase):
	def test_nullable_oneof_allof(self):
		(op,) = parse_openapi(load("v31.json"))
		p = {x["fieldname"]: x for x in flatten_schema(op.request_body["schema"])}
		self.assertEqual(p["a"]["type"], "string")
		self.assertTrue(p["a"]["required"])
		self.assertEqual(p["b"]["type"], "integer")
		self.assertEqual(p["c"]["type"], "string")
		self.assertIn("one of 2", p["c"]["description"])
		self.assertEqual(p["d"]["type"], "object")
		self.assertEqual(p["e"]["items_type"], "string")

	def test_allof_merges_properties(self):
		from huf.ai.openapi_import.schema_flatten import simplify_schema

		s = simplify_schema(
			{
				"allOf": [
					{"properties": {"a": {"type": "string"}}, "required": ["a"]},
					{"properties": {"b": {"type": "integer"}}},
				]
			}
		)
		self.assertEqual(set(s["properties"]), {"a", "b"})
		self.assertEqual(s["required"], ["a"])

	def test_non_object_body_single_param(self):
		self.assertEqual(
			flatten_schema({"type": "array", "items": {"type": "string"}})[0]["fieldname"], "body"
		)
		self.assertEqual(flatten_schema({}), [])


class TestSwagger2(unittest.TestCase):
	def setUp(self):
		self.ops = {o.operation_id: o for o in parse_openapi(load("swagger2.yaml"))}

	def test_upconvert(self):
		get = self.ops["getitem"]
		self.assertEqual(get.servers, ["https://api.example.com/v2"])
		self.assertEqual(get.response_schema["properties"]["n"]["type"], "string")
		self.assertEqual(
			{p["name"]: p["schema"]["type"] for p in get.params}, {"id": "string", "q": "integer"}
		)
		put = self.ops["putitem"]
		self.assertEqual(put.request_body["content_type"], "application/json")
		self.assertTrue(put.request_body["required"])
		self.assertEqual(put.request_body["schema"]["required"], ["n"])

	def test_multipart_flagged_not_failed(self):
		self.assertTrue(self.ops["upload"].unsupported)


class TestCircular(unittest.TestCase):
	def test_terminates(self):
		(op,) = parse_openapi(load("circular.json"))
		nxt = op.request_body["schema"]["properties"]["next"]
		self.assertIn("circular", nxt["description"])
		self.assertIn("circular", json.dumps(op.response_schema))


class TestLimitsAndSafety(unittest.TestCase):
	def test_remote_ref_rejected(self):
		spec = {
			"openapi": "3.0.0",
			"paths": {"/x": {"get": {"parameters": [{"$ref": "http://evil/x.json"}]}}},
		}
		with self.assertRaises(OpenAPIImportError):
			parse_openapi(spec)
		spec["paths"]["/x"]["get"]["parameters"] = [{"$ref": "file:///etc/passwd"}]
		with self.assertRaises(OpenAPIImportError):
			parse_openapi(spec)

	def test_missing_ref(self):
		spec = {"openapi": "3.0.0", "paths": {"/x": {"get": {"parameters": [{"$ref": "#/nope"}]}}}}
		with self.assertRaises(OpenAPIImportError):
			parse_openapi(spec)

	def test_size_limit(self):
		with self.assertRaises(OpenAPIImportError):
			parse_openapi(b" " * (P.MAX_SPEC_BYTES + 1))

	def test_operation_limit(self):
		paths = {f"/p{i}": {"get": {}} for i in range(P.MAX_OPERATIONS + 1)}
		with self.assertRaises(OpenAPIImportError):
			parse_openapi({"openapi": "3.0.0", "paths": paths})
		ok = {f"/p{i}": {"get": {}} for i in range(P.MAX_OPERATIONS)}
		self.assertEqual(len(parse_openapi({"openapi": "3.0.0", "paths": ok})), P.MAX_OPERATIONS)

	def test_ref_depth_limit(self):
		schemas = {
			f"S{i}": {"properties": {"n": {"$ref": f"#/components/schemas/S{i + 1}"}}} for i in range(40)
		}
		schemas["S40"] = {"type": "string"}
		spec = {
			"openapi": "3.0.0",
			"components": {"schemas": schemas},
			"paths": {
				"/x": {
					"get": {
						"parameters": [
							{"name": "q", "in": "query", "schema": {"$ref": "#/components/schemas/S0"}}
						]
					}
				}
			},
		}
		with self.assertRaises(OpenAPIImportError):
			parse_openapi(spec)

	def test_billion_laughs_budget(self):
		schemas = {"L0": {"type": "string"}}
		for i in range(1, 30):
			schemas[f"L{i}"] = {
				"properties": {
					"a": {"$ref": f"#/components/schemas/L{i - 1}"},
					"b": {"$ref": f"#/components/schemas/L{i - 1}"},
				}
			}
		spec = {
			"openapi": "3.0.0",
			"components": {"schemas": schemas},
			"paths": {
				"/x": {
					"get": {
						"parameters": [
							{"name": "q", "in": "query", "schema": {"$ref": "#/components/schemas/L19"}}
						]
					}
				}
			},
		}
		with self.assertRaises(OpenAPIImportError):
			parse_openapi(spec)

	def test_deep_nesting(self):
		node = {}
		cur = node
		for _ in range(P.MAX_NESTING + 5):
			cur["a"] = {}
			cur = cur["a"]
		with self.assertRaises(OpenAPIImportError):
			parse_openapi({"openapi": "3.0.0", "paths": {}, "x": node})

	def test_unsafe_yaml_not_executed(self):
		with self.assertRaises(OpenAPIImportError):
			parse_openapi("openapi: 3.0.0\nx: !!python/object/apply:os.system ['true']\n")

	def test_not_openapi(self):
		for bad in ("[]", "{}", '{"openapi": "2"}', "just text: [", "", "123"):
			with self.assertRaises(OpenAPIImportError, msg=bad):
				parse_openapi(bad)

	def test_name_truncation_and_unique(self):
		paths = {f"/{'a' * 100}{i}": {"get": {"operationId": "a" * 100}} for i in range(3)}
		names = [o.operation_id for o in parse_openapi({"openapi": "3.0.0", "paths": paths})]
		self.assertEqual(len(set(names)), 3)
		self.assertTrue(all(len(n) <= 64 for n in names))

	def test_fuzz_only_import_error(self):
		rng = random.Random(7)  # noqa: S311
		base = json.loads(load("petstore.json"))

		def mutate(node):
			if isinstance(node, dict):
				for k in list(node):
					r = rng.random()
					if r < 0.05:
						node[k] = rng.choice([None, 1, "x", [], {}, [1], {"$ref": "#/paths"}, True])
					else:
						mutate(node[k])
			elif isinstance(node, list):
				for i, v in enumerate(node):
					if rng.random() < 0.05:
						node[i] = rng.choice([None, 3, "s", {}])
					else:
						mutate(v)

		for _ in range(300):
			doc = json.loads(json.dumps(base))
			mutate(doc)
			try:
				parse_openapi(doc)
			except OpenAPIImportError:
				pass


class TestPathItemRefAndSecurity(unittest.TestCase):
	def test_path_item_ref_resolved_and_null_security(self):
		doc = {
			"openapi": "3.0.0",
			"x-shared": {"get": {"operationId": "shared", "security": None, "responses": {}}},
			"paths": {"/a": {"$ref": "#/x-shared"}},
		}
		ops = parse_openapi(doc)
		self.assertEqual([o.operation_id for o in ops], ["shared"])
		self.assertEqual(ops[0].security, [])
