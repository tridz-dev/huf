"""Tests for breaking-change detection on OpenAPI re-import (T08-PR6).

Unit matrix runs anywhere. Integration (pending-update flow) needs a bench:
bench --site <site> run-tests --app huf --module huf.ai.openapi_import.tests.test_openapi_import_diff
"""

import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.openapi_import import api
from huf.ai.openapi_import.diff import (
	SEVERITY_BREAKING,
	breaking_operation_ids,
	diff_snapshots,
	has_breaking,
)
from huf.ai.openapi_import.normalize import parse_openapi

BASE_SPEC = {
	"openapi": "3.0.3",
	"info": {"title": "Pet Shop", "version": "1"},
	"paths": {
		"/pets": {
			"get": {
				"operationId": "listpets",
				"parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer"}}],
				"responses": {
					"200": {
						"description": "ok",
						"content": {
							"application/json": {
								"schema": {
									"type": "object",
									"required": ["items"],
									"properties": {"items": {"type": "array"}},
								}
							}
						},
					}
				},
			},
			"post": {
				"operationId": "createpet",
				"requestBody": {
					"required": False,
					"content": {
						"application/json": {
							"schema": {
								"type": "object",
								"required": ["name"],
								"properties": {"name": {"type": "string"}},
							}
						}
					},
				},
				"responses": {"201": {"description": "c"}},
			},
		},
		"/pets/{petId}": {
			"parameters": [{"name": "petId", "in": "path", "required": True, "schema": {"type": "string"}}],
			"delete": {"operationId": "deletepet", "responses": {"204": {"description": "gone"}}},
		},
	},
}


def _sigs(spec=None):
	ops = parse_openapi(json.dumps(spec or BASE_SPEC))
	return [api._signature(op, _kind(op)) for op in ops]


def _kind(op):
	return "destructive" if op.method == "DELETE" else ("write" if op.method == "POST" else "read")


def _spec(mutate):
	spec = copy.deepcopy(BASE_SPEC)
	mutate(spec)
	return spec


def _categories(old_spec, new_spec, op_id=None):
	changes = diff_snapshots(_sigs(old_spec), _sigs(new_spec))
	return sorted(c.category for c in changes if op_id is None or c.operation_id == op_id)


class TestDiffMatrix(unittest.TestCase):
	def test_identical_specs_have_no_changes(self):
		self.assertEqual(diff_snapshots(_sigs(), _sigs()), [])

	def test_empty_or_missing_snapshot_yields_nothing(self):
		self.assertEqual(diff_snapshots(None, _sigs()), [])
		self.assertEqual(diff_snapshots([], _sigs()), [])
		self.assertEqual(diff_snapshots("garbage", _sigs()), [])

	def test_removed_operation_is_breaking(self):
		new = _spec(lambda s: s["paths"]["/pets"].pop("post"))
		changes = diff_snapshots(_sigs(), _sigs(new))
		self.assertIn(("operation_removed", "createpet"), [(c.category, c.operation_id) for c in changes])
		self.assertTrue(has_breaking(changes))
		self.assertEqual(breaking_operation_ids(changes), {"createpet"})

	def test_added_operation_is_info(self):
		new = _spec(
			lambda s: s["paths"]["/pets"].update(
				{"put": {"operationId": "putpet", "responses": {"200": {"description": "x"}}}}
			)
		)
		changes = diff_snapshots(_sigs(), _sigs(new))
		self.assertEqual([(c.category, c.severity) for c in changes], [("operation_added", "info")])
		self.assertFalse(has_breaking(changes))

	def test_method_or_path_change_is_breaking(self):
		new = _spec(
			lambda s: (
				s["paths"]["/pets"]["get"].update({"operationId": "listpets"})
				or s["paths"].update({"/animals": s["paths"].pop("/pets")})
			)
		)
		self.assertIn("method_or_path_changed", _categories(BASE_SPEC, new, "listpets"))

	def test_new_required_param_is_breaking_new_optional_is_info(self):
		req = _spec(
			lambda s: s["paths"]["/pets"]["get"]["parameters"].append(
				{"name": "owner", "in": "query", "required": True, "schema": {"type": "string"}}
			)
		)
		opt = _spec(
			lambda s: s["paths"]["/pets"]["get"]["parameters"].append(
				{"name": "owner", "in": "query", "schema": {"type": "string"}}
			)
		)
		self.assertIn("required_param_added", _categories(BASE_SPEC, req, "listpets"))
		self.assertIn("param_added", _categories(BASE_SPEC, opt, "listpets"))
		self.assertNotIn("required_param_added", _categories(BASE_SPEC, opt, "listpets"))

	def test_removed_param_is_breaking(self):
		new = _spec(lambda s: s["paths"]["/pets"]["get"].update({"parameters": []}))
		changes = diff_snapshots(_sigs(), _sigs(new))
		self.assertIn(("param_removed", "listpets"), [(c.category, c.operation_id) for c in changes])

	def test_optional_param_becoming_required_is_breaking(self):
		new = _spec(lambda s: s["paths"]["/pets"]["get"]["parameters"][0].update({"required": True}))
		self.assertIn("param_now_required", _categories(BASE_SPEC, new, "listpets"))

	def test_param_type_narrowed_vs_widened(self):
		changed = _spec(
			lambda s: s["paths"]["/pets"]["get"]["parameters"][0].update({"schema": {"type": "string"}})
		)
		widened = _spec(
			lambda s: s["paths"]["/pets"]["get"]["parameters"][0].update({"schema": {"type": "number"}})
		)
		self.assertIn("param_type_changed", _categories(BASE_SPEC, changed, "listpets"))
		self.assertIn("param_type_widened", _categories(BASE_SPEC, widened, "listpets"))
		self.assertNotIn("param_type_changed", _categories(BASE_SPEC, widened, "listpets"))

	def test_enum_introduced_or_values_removed_is_narrowing(self):
		def with_enum(values):
			def f(s):
				s["paths"]["/pets"]["get"]["parameters"][0]["schema"] = {"type": "integer", "enum": values}

			return f

		base = _spec(with_enum([1, 2, 3]))
		self.assertIn("param_enum_narrowed", _categories(base, _spec(with_enum([1, 2])), "listpets"))
		self.assertIn("param_enum_narrowed", _categories(BASE_SPEC, _spec(with_enum([1])), "listpets"))
		self.assertEqual(_categories(base, _spec(with_enum([1, 2, 3, 4])), "listpets"), [])

	def test_required_body_field_added_is_breaking(self):
		new = _spec(
			lambda s: s["paths"]["/pets"]["post"]["requestBody"]["content"]["application/json"][
				"schema"
			].update({"required": ["name", "age"]})
		)
		changes = diff_snapshots(_sigs(), _sigs(new))
		self.assertIn(("required_body_field_added", "age"), [(c.category, c.detail) for c in changes])

	def test_body_becoming_required_and_body_removed(self):
		req = _spec(lambda s: s["paths"]["/pets"]["post"]["requestBody"].update({"required": True}))
		removed = _spec(lambda s: s["paths"]["/pets"]["post"].pop("requestBody"))
		self.assertIn("body_now_required", _categories(BASE_SPEC, req, "createpet"))
		self.assertIn("body_removed", _categories(BASE_SPEC, removed, "createpet"))

	def test_body_added_optional_is_info_required_is_breaking(self):
		no_body = _spec(lambda s: s["paths"]["/pets"]["post"].pop("requestBody"))
		self.assertIn("body_added_optional", _categories(no_body, BASE_SPEC, "createpet"))
		self.assertIn(
			"body_added_required",
			_categories(
				no_body,
				_spec(lambda s: s["paths"]["/pets"]["post"]["requestBody"].update({"required": True})),
				"createpet",
			),
		)

	def test_response_required_field_removed_is_breaking(self):
		new = _spec(
			lambda s: s["paths"]["/pets"]["get"]["responses"]["200"]["content"]["application/json"][
				"schema"
			].update({"required": []})
		)
		changes = diff_snapshots(_sigs(), _sigs(new))
		self.assertIn(("response_required_field_removed", "items"), [(c.category, c.detail) for c in changes])

	def test_security_change_is_breaking(self):
		new = _spec(lambda s: s["paths"]["/pets"]["get"].update({"security": [{"apiKey": []}]}))
		self.assertIn("security_changed", _categories(BASE_SPEC, new, "listpets"))

	def test_classification_escalation_breaking_relaxation_info(self):
		old = _sigs()
		escalated = copy.deepcopy(old)
		escalated[0]["kind"] = "write"  # listpets was read
		changes = diff_snapshots(old, escalated)
		self.assertIn(
			("classification_escalated", SEVERITY_BREAKING), [(c.category, c.severity) for c in changes]
		)
		relaxed = diff_snapshots(escalated, old)
		self.assertEqual([c.severity for c in relaxed], ["info"])

	def test_deprecation_is_warning_only(self):
		new = _spec(lambda s: s["paths"]["/pets"]["get"].update({"deprecated": True}))
		changes = diff_snapshots(_sigs(), _sigs(new))
		self.assertEqual([(c.category, c.severity) for c in changes], [("deprecated", "warning")])

	def test_legacy_snapshot_without_new_keys_skips_those_checks(self):
		legacy = _sigs()
		for sig in legacy:
			for key in ("param_schemas", "body_contract", "response_required"):
				sig.pop(key, None)
		new = _spec(
			lambda s: s["paths"]["/pets"]["get"]["parameters"][0].update({"schema": {"type": "string"}})
		)
		self.assertEqual(diff_snapshots(legacy, _sigs(new)), [])


class TestDiffApiEndpoints(unittest.TestCase):
	"""Pure checks on the snapshot shape the commit path stores."""

	def test_signature_has_contract_keys_and_no_descriptions(self):
		sig = api._signature(parse_openapi(json.dumps(BASE_SPEC))[1], "write")
		self.assertEqual(sig["body_contract"], {"required": False, "fields": ["name"]})
		self.assertEqual(sig["response_required"], [])
		self.assertNotIn("description", sig)

	def test_load_snapshot_tolerates_garbage(self):
		self.assertEqual(api._load_snapshot(None), [])
		self.assertEqual(api._load_snapshot("{not json"), [])
		self.assertEqual(api._load_snapshot('{"a": 1}'), [])


class TestPendingUpdateFlow(unittest.TestCase):
	"""Integration (bench): a breaking re-import is parked as Update Pending until acknowledged."""

	SERVICE = "t08pr6"
	BASE = "https://api.example.com/v1"
	USER = "t08pr6.admin@example.com"

	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		frappe.conf[api.FLAG] = 1
		cls._clean()

	@classmethod
	def _clean(cls):
		for name in frappe.get_all(
			"Agent Tool Function", filters={"tool_name": ["like", f"{cls.SERVICE}__%"]}, pluck="name"
		):
			frappe.delete_doc("Agent Tool Function", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("OpenAPI Import", filters={"service": cls.SERVICE}, pluck="name"):
			frappe.delete_doc("OpenAPI Import", name, force=True, ignore_permissions=True)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		cls._clean()
		frappe.conf.pop(api.FLAG, None)
		frappe.db.rollback()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.conf[api.FLAG] = 1
		self._clean()

	def _commit(self, spec, **kw):
		args = {
			"selected_operation_ids": ["listpets", "createpet", "deletepet"],
			"base_url": self.BASE,
			"spec_text": json.dumps(spec),
			"service": self.SERVICE,
			"title": "Pet Shop",
		}
		args.update(kw)
		return api.commit(**args)

	def _removed_post_spec(self):
		return _spec(lambda s: s["paths"]["/pets"].pop("post"))

	def test_breaking_reimport_is_parked_without_touching_tools(self):
		first = self._commit(BASE_SPEC)
		createpet = f"{self.SERVICE}__createpet"
		frappe.db.set_value("Agent Tool Function", createpet, "description", "Admin wording")
		before = frappe.db.get_value("Agent Tool Function", createpet, "modified")

		out = self._commit(
			self._removed_post_spec(),
			selected_operation_ids=["listpets", "deletepet"],
			import_name=first["import"],
		)

		self.assertEqual(out["status"], "Update Pending")
		self.assertEqual(out["tools"], [])
		self.assertTrue(any(c["category"] == "operation_removed" for c in out["breaking_changes"]))
		self.assertEqual(frappe.db.get_value("OpenAPI Import", first["import"], "status"), "Update Pending")
		self.assertEqual(frappe.db.get_value("Agent Tool Function", createpet, "modified"), before)
		self.assertEqual(
			frappe.db.get_value("Agent Tool Function", createpet, "description"), "Admin wording"
		)

	def test_acknowledged_breaking_reimport_applies_and_clears_pending(self):
		first = self._commit(BASE_SPEC)
		out = self._commit(
			self._removed_post_spec(),
			selected_operation_ids=["listpets", "deletepet"],
			import_name=first["import"],
			acknowledge_breaking=1,
		)
		self.assertEqual(out["status"], "Imported")
		self.assertTrue(out["breaking_changes"])
		self.assertEqual(frappe.db.get_value("OpenAPI Import", first["import"], "status"), "Imported")

	def test_non_breaking_reimport_is_not_gated(self):
		first = self._commit(BASE_SPEC)
		extra = _spec(
			lambda s: s["paths"]["/pets"]["get"]["parameters"].append(
				{"name": "x", "in": "query", "schema": {"type": "string"}}
			)
		)
		out = self._commit(extra, import_name=first["import"])
		self.assertEqual(out["status"], "Imported")
		self.assertFalse(any(c["severity"] == SEVERITY_BREAKING for c in out["breaking_changes"]))

	def test_pending_response_lists_affected_agents(self):
		first = self._commit(BASE_SPEC)
		out = self._commit(
			self._removed_post_spec(),
			selected_operation_ids=["listpets", "deletepet"],
			import_name=first["import"],
		)
		self.assertEqual(out["affected"][0]["tool"], f"{self.SERVICE}__createpet")
		self.assertEqual(out["affected"][0]["agents"], [])

	def test_flag_off_still_denied(self):
		frappe.conf.pop(api.FLAG, None)
		with self.assertRaises(frappe.PermissionError):
			self._commit(BASE_SPEC)
