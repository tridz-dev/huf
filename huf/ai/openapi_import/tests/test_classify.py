import unittest

from huf.ai.openapi_import.classify import KIND_DESTRUCTIVE, KIND_READ, KIND_WRITE, classify
from huf.ai.openapi_import.normalize import OperationSpec
from huf.ai.tools.types import openapi_safety_fields


def op(method, path="/things", op_id="", summary="", body=None, **extra):
	data = {"method": method, "path": path, "operation_id": op_id, "summary": summary, "request_body": body}
	data.update(extra)
	return data


READ_CASES = [
	("GET", "/pets", "listPets", "", None),
	("GET", "/pets/{petId}", "getPetById", "Find pet", None),
	("HEAD", "/status", "", "", None),
	("OPTIONS", "/pets", "", "", None),
	("GET", "/inventory/count", "", "", None),
]
WRITE_CASES = [
	("GET", "/pets", "", "", {"content": {}}),  # GET with body
	("GET", "/pets", "", "", None, {"x-custom": 1}),  # vendor hint on GET
	("GET", "/pets/run", "", "", None),  # action verb on GET
	("GET", "/orders/approve", "", "", None),
	("POST", "/pets", "createPet", "", {"content": {}}),
	("POST", "/pets/search", "searchPets", "", {"content": {}}),  # no override -> write
	("POST", "/pets/list", "listPets", "", None),
	("POST", "/lookup", "lookupThing", "", None),
	("POST", "/query", "runQuery", "", None),
	("PUT", "/pets/{id}", "replacePet", "", {"content": {}}),
	("PATCH", "/pets/{id}", "patchPet", "", {"content": {}}),
	("PUT", "/pets/{id}/tags", "", "", None),
	("PATCH", "/settings", "", "", None),
	("TRACE", "/pets", "", "", None),
	("", "/pets", "", "", None),
	("CONNECT", "/pets", "", "", None),
	("POST", "/widgets", "", "", None),
	("GET", "/widgets/status", "", "", None, {"x-huf-risk": "write"}),  # tighten a read
	("PUT", "/widgets", "", "", None, {"x-huf-risk": "bogus"}),  # invalid vendor ignored
]
DESTRUCTIVE_CASES = [
	("DELETE", "/pets/{id}", "deletePet", "", None),
	("DELETE", "/pets", "", "", None),
	("POST", "/orders/{id}/cancel", "cancelOrder", "", None),
	("POST", "/payments/{id}/refund", "", "", None),
	("POST", "/tokens/{id}/revoke", "", "", None),
	("POST", "/cache/purge", "", "", None),
	("POST", "/vms/{id}/terminate", "", "", None),
	("POST", "/devices/{id}/reset", "", "", None),
	("POST", "/wallet/transfer", "", "", None),
	("POST", "/invoices/charge", "", "", None),
	("POST", "/payments", "", "", None),
	("POST", "/messages/send", "", "", None),
	("PUT", "/accounts/{id}/pay", "", "", None),
	("PATCH", "/items/{id}", "removeItem", "", None),
	("GET", "/sessions/revoke", "", "", None),  # destructive verb wins over read
	("POST", "/search/delete", "searchAndDelete", "", None),
	("POST", "/things", "", "Send a reminder", None),
	("POST", "/things", "deleteThing", "", None),
	("PUT", "/things", "", "Reset all", None),
	("POST", "/things", "", "", None, {"x-huf-risk": "destructive"}),
	("GET", "/things", "", "", None, {"x-huf-risk": "destructive"}),
]


class TestClassifyTable(unittest.TestCase):
	def test_read_cases(self):
		for case in READ_CASES:
			method, path, oid, summary, body = case[:5]
			with self.subTest(case=case):
				self.assertEqual(classify(op(method, path, oid, summary, body))["kind"], KIND_READ)

	def test_write_cases(self):
		for case in WRITE_CASES:
			method, path, oid, summary, body = case[:5]
			extra = case[5] if len(case) > 5 else {}
			with self.subTest(case=case):
				self.assertEqual(classify(op(method, path, oid, summary, body, **extra))["kind"], KIND_WRITE)

	def test_destructive_cases(self):
		for case in DESTRUCTIVE_CASES:
			method, path, oid, summary, body = case[:5]
			extra = case[5] if len(case) > 5 else {}
			with self.subTest(case=case):
				self.assertEqual(
					classify(op(method, path, oid, summary, body, **extra))["kind"], KIND_DESTRUCTIVE
				)

	def test_corpus_of_mutating_verbs_never_read(self):
		verbs = [
			"create",
			"update",
			"delete",
			"send",
			"pay",
			"refund",
			"approve",
			"execute",
			"submit",
			"sync",
		]
		for method in ("POST", "PUT", "PATCH", "DELETE"):
			for verb in verbs:
				with self.subTest(method=method, verb=verb):
					kind = classify(
						op(method, f"/{verb}", verb, "", None), risk_override="read", interactive=True
					)
					self.assertNotEqual(kind["kind"], KIND_READ)


class TestOverrides(unittest.TestCase):
	def test_post_read_override_requires_interactive(self):
		o = op("POST", "/pets/search", "searchPets", "", {"content": {}})
		self.assertEqual(classify(o, risk_override="read")["kind"], KIND_WRITE)
		res = classify(o, risk_override="read", interactive=True)
		self.assertEqual(res["kind"], KIND_READ)
		self.assertIn("override:post-read-allowlist", res["reasons"])

	def test_override_needs_operation_id_match(self):
		o = op("POST", "/search", "createThing", "", None)
		self.assertEqual(classify(o, risk_override="read", interactive=True)["kind"], KIND_WRITE)

	def test_override_needs_allowlist_term(self):
		o = op("POST", "/pets", "createPet", "", None)
		self.assertEqual(classify(o, risk_override="read", interactive=True)["kind"], KIND_WRITE)

	def test_destructive_verb_blocks_read_override(self):
		o = op("POST", "/search/delete", "searchDelete", "", None)
		self.assertEqual(classify(o, risk_override="read", interactive=True)["kind"], KIND_DESTRUCTIVE)

	def test_put_delete_never_read_even_with_override(self):
		for method in ("PUT", "PATCH", "DELETE"):
			o = op(method, "/search", "search", "", None)
			self.assertNotEqual(classify(o, risk_override="read", interactive=True)["kind"], KIND_READ)

	def test_override_tightens_only(self):
		self.assertEqual(classify(op("GET", "/a"), risk_override="destructive")["kind"], KIND_DESTRUCTIVE)
		self.assertEqual(classify(op("DELETE", "/a"), risk_override="write")["kind"], KIND_DESTRUCTIVE)
		self.assertEqual(classify(op("GET", "/a"), risk_override="read")["kind"], KIND_READ)


class TestInputsAndReasons(unittest.TestCase):
	def test_operation_spec_input(self):
		spec = OperationSpec(operation_id="listpets", method="get", path="/pets")
		self.assertEqual(classify(spec)["kind"], KIND_READ)
		spec = OperationSpec(operation_id="deletepet", method="delete", path="/pets/{id}")
		self.assertEqual(classify(spec)["kind"], KIND_DESTRUCTIVE)

	def test_unclassifiable_input_is_write(self):
		self.assertEqual(classify(None)["kind"], KIND_WRITE)
		self.assertEqual(classify(object())["kind"], KIND_WRITE)

	def test_reasons_recorded(self):
		res = classify(op("DELETE", "/a"))
		self.assertEqual(res["reasons"], ["method:DELETE"])
		self.assertIn("unknown-method:FOO", classify(op("FOO", "/a"))["reasons"][0])

	def test_camel_case_operation_id_tokenised(self):
		self.assertEqual(classify(op("POST", "/x", "removeAllItems"))["kind"], KIND_DESTRUCTIVE)
		self.assertEqual(classify(op("POST", "/x", "payrollRun"))["kind"], KIND_DESTRUCTIVE)


class TestSafetyFields(unittest.TestCase):
	def test_mapping(self):
		self.assertEqual(openapi_safety_fields("read"), {"is_read_only": 1, "requires_confirmation": 0})
		self.assertEqual(openapi_safety_fields("write"), {"is_read_only": 0, "requires_confirmation": 1})
		self.assertEqual(
			openapi_safety_fields("destructive"),
			{"is_read_only": 0, "requires_confirmation": 1, "required_roles": "System Manager"},
		)

	def test_loosened_roles_only_when_given(self):
		self.assertEqual(openapi_safety_fields("destructive", loosened_roles="Ops")["required_roles"], "Ops")

	def test_unknown_kind_falls_back_to_write(self):
		self.assertEqual(openapi_safety_fields("weird"), {"is_read_only": 0, "requires_confirmation": 1})

	def test_unhashable_risk_values_do_not_crash(self):
		self.assertEqual(classify(op("GET", "/pets", **{"x-huf-risk": ["write"]}))["kind"], KIND_READ)
		self.assertEqual(classify(op("GET", "/pets"), risk_override=["write"])["kind"], KIND_READ)
