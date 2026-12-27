"""Fixes found by applying a whole business through the HTTP API: DDL in an atomic apply, and JSON for database dates."""

from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import MagicMock

import frappe
from frappe.tests import IntegrationTestCase

from huf.api.v1.config import appliers, engine, schemas
from huf.api.v1.config.appliers.skill import SkillApplier
from huf.api.v1.config.options import PlanOptions
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.router import ApiV1Router

TABLE = "Dfix Atomic Table"


class _LateSkill(SkillApplier):
	kind = "LateSkill"


class _SentSkill(SkillApplier):
	"""An item that reaches a third party: its effect survives a rollback."""

	kind = "SentSkill"
	external = True

	def create(self, manifest):
		super().create(manifest)
		return {"operation_id": f"op_{manifest.name}", "docname": manifest.name}


class _BoomExternal(_SentSkill):
	kind = "BoomExternal"

	def create(self, manifest):
		raise frappe.ValidationError("refused by the third party")


class _BoomSkill(SkillApplier):
	kind = "BoomSkill"

	def create(self, manifest):
		raise frappe.ValidationError("boom")


def _m(kind, name, **spec):
	return {"apiVersion": "huf.dev/v1", "kind": kind, "metadata": {"name": name}, "spec": spec}


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


class TestAtomicApplyAcrossDdl(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		for cls in (_LateSkill, _BoomSkill, _SentSkill, _BoomExternal):
			appliers.register(cls())
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		for kind in ("LateSkill", "BoomSkill", "SentSkill", "BoomExternal"):
			appliers._REGISTRY.pop(kind, None)
			if kind in appliers.APPLY_ORDER:
				appliers.APPLY_ORDER.remove(kind)
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		for reg in frappe.get_all("Huf Data Table", filters={"table_name": TABLE}, fields=["name", "doctype_name"]):
			if frappe.db.exists("DocType", reg.doctype_name):
				frappe.delete_doc("DocType", reg.doctype_name, force=True, ignore_permissions=True)
			frappe.delete_doc("Huf Data Table", reg.name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Skill", filters={"name": ["like", "dfix-%"]}, pluck="name"):
			frappe.delete_doc("Skill", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Resource", filters={"resource_name": ["like", "%dfix%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def test_a_failure_after_a_table_is_created_does_not_crash_and_keeps_only_what_the_commit_made_permanent(self):
		skill = {"title": "x", "status": "Active"}
		manifests = _parse(
			_m("Skill", "dfix-before", **skill),
			_m("DataTable", TABLE, fields=[{"fieldname": "note", "label": "Note", "fieldtype": "Data"}]),
			_m("LateSkill", "dfix-after", **skill),
			_m("BoomSkill", "dfix-boom", **skill),
		)
		res = engine.apply(manifests, atomic=True, opts=PlanOptions())
		assert res["applied"] is False
		status = {i["name"]: i["status"] for i in res["items"]}
		assert status == {"dfix-before": "applied", TABLE: "applied", "dfix-after": "rolled_back", "dfix-boom": "failed"}
		assert "atomic_partial" in res and "DataTable" in res["atomic_partial"]
		assert frappe.db.exists("DocType", f"HF {TABLE}") and frappe.db.exists("Skill", "dfix-before")
		assert not frappe.db.exists("Skill", "dfix-after")

	def test_an_atomic_failure_without_ddl_still_rolls_everything_back(self):
		skill = {"title": "x", "status": "Active"}
		res = engine.apply(_parse(_m("Skill", "dfix-one", **skill), _m("BoomSkill", "dfix-boom", **skill)), atomic=True, opts=PlanOptions())
		assert res["applied"] is False and "atomic_partial" not in res
		assert {i["name"]: i["status"] for i in res["items"]} == {"dfix-one": "rolled_back", "dfix-boom": "failed"}
		assert not frappe.db.exists("Skill", "dfix-one")


	def test_an_external_item_that_already_left_is_reported_not_called_rolled_back(self):
		skill = {"title": "x", "status": "Active"}
		manifests = _parse(
			_m("Skill", "dfix-local", **skill), _m("SentSkill", "dfix-sent", **skill), _m("BoomExternal", "dfix-refused", **skill),
		)
		res = engine.apply(manifests, atomic=True, opts=PlanOptions())
		assert res["applied"] is False
		assert {i["name"]: i["status"] for i in res["items"]} == {"dfix-local": "rolled_back", "dfix-sent": "kept_external", "dfix-refused": "failed"}
		assert res["external_kept"] == [{"kind": "SentSkill", "name": "dfix-sent", "docname": "dfix-sent", "operation_id": "op_dfix-sent"}]
		assert "third party" in res["atomic_external"]
		assert not frappe.db.exists("Skill", "dfix-local")

	def test_without_an_external_item_the_result_has_no_external_note(self):
		skill = {"title": "x", "status": "Active"}
		res = engine.apply(_parse(_m("Skill", "dfix-one", **skill), _m("BoomSkill", "dfix-boom", **skill)), atomic=True, opts=PlanOptions())
		assert "external_kept" not in res and "atomic_external" not in res


class TestRouterJson(IntegrationTestCase):
	def test_success_bodies_with_database_dates_serialise(self):
		router = ApiV1Router("huf/api/v1/config/bundles/x", 200)
		router.build_response = MagicMock(side_effect=lambda body, headers=None, http_status_code=200: body)
		body = router._render_success({"resources": [{"applied_at": datetime(2026, 12, 26, 10, 30)}]}, "req-1")
		assert json.loads(body)["data"]["resources"][0]["applied_at"] == "2026-12-26 10:30:00"
