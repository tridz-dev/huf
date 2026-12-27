# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``DataTable`` config kind: create, no-op re-apply, add field = update, destructive changes plan-only, prune, service role."""

from __future__ import annotations

import unittest

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.service_access import service_users
from huf.api.v1.config import engine, kind_schemas, schemas
from huf.api.v1.config.options import PlanOptions

NAME = "Cfgdt Bookings"
DOCTYPE = f"HF {NAME}"
FIELDS = [
	{"fieldname": "customer_phone", "label": "Customer Phone", "fieldtype": "Data", "reqd": 1},
	{"fieldname": "slot", "label": "Slot", "fieldtype": "Data"},
	{"fieldname": "address", "label": "Address", "fieldtype": "Small Text"},
]


def _parse(*manifests):
	return schemas.parse_request({"manifests": list(manifests)})[0]


def _manifest(name=NAME, fields=None, **spec):
	return {"apiVersion": "huf.dev/v1", "kind": "DataTable", "metadata": {"name": name}, "spec": {"fields": fields or FIELDS, **spec}}


class TestShape(unittest.TestCase):
	def test_schema_and_validation(self):
		props = kind_schemas.kind_schema("DataTable")["properties"]["spec"]["properties"]
		for key in ("fields", "allow_destructive", "autoname_method", "title_field", "description"):
			self.assertIn(key, props)
		for bad in ({"fields": []}, {"fields": [{"fieldtype": "Data", "bogus": 1}]}, {"fields": ["x"]}, {"allow_destructive": "yes"}):
			with self.assertRaises(Exception, msg=str(bad)):
				engine.validate_manifests(_parse({**_manifest(), "spec": {"fields": FIELDS, **bad}}))
		engine.validate_manifests(_parse(_manifest()))


class TestDataTableKind(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def tearDown(self):
		frappe.set_user("Administrator")
		self._cleanup()

	def _cleanup(self):
		frappe.db.rollback()
		for reg in frappe.get_all("Huf Data Table", filters={"table_name": ["like", "Cfgdt%"]}, fields=["name", "doctype_name"]):
			if frappe.db.exists("DocType", reg.doctype_name):
				frappe.delete_doc("DocType", reg.doctype_name, force=True, ignore_permissions=True)
			frappe.delete_doc("Huf Data Table", reg.name, force=True, ignore_permissions=True)
		for dt, filt in (("Huf Config Resource", {"resource_name": ["like", "Cfgdt%"]}), ("Huf Config Revision", {"bundle": ["like", "cfgdt/%"]})):
			for name in frappe.get_all(dt, filters=filt, pluck="name"):
				frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _plan(self, *manifests, **opts):
		return engine.plan(_parse(*manifests), PlanOptions(**opts), save=False)

	def _apply(self, *manifests, **opts):
		return engine.apply(_parse(*manifests), opts=PlanOptions(**opts))

	def _fieldnames(self):
		frappe.clear_cache(doctype=DOCTYPE)
		return [f.fieldname for f in frappe.get_meta(DOCTYPE).fields]

	def test_create_then_reapply_is_a_noop_and_a_new_field_is_one_update(self):
		res = self._apply(_manifest(description="Pickup bookings", table_group="Laundry"))
		self.assertTrue(res["applied"], res)
		self.assertEqual(self._fieldnames(), ["customer_phone", "slot", "address"])
		reg = frappe.get_doc("Huf Data Table", {"table_name": NAME})
		self.assertEqual((reg.description, reg.table_group, reg.field_count), ("Pickup bookings", "Laundry", 3))
		self.assertEqual(self._plan(_manifest(description="Pickup bookings", table_group="Laundry"))["summary"]["noop"], 1)
		more = FIELDS + [{"fieldname": "status", "label": "Status", "fieldtype": "Select", "options": "Booked\nDone"}]
		item = self._plan(_manifest(fields=more, description="Pickup bookings", table_group="Laundry"))["items"][0]
		self.assertEqual(item["action"], "update")
		self.assertEqual(item["changes"][0]["added"], ["status"])
		self.assertTrue(self._apply(_manifest(fields=more, description="Pickup bookings", table_group="Laundry"))["applied"])
		self.assertEqual(self._fieldnames(), ["customer_phone", "slot", "address", "status"])
		frappe.get_doc({"doctype": DOCTYPE, "customer_phone": "971500000001", "status": "Booked"}).insert(ignore_permissions=True)  # a record can be written

	def test_a_metadata_change_alone_is_an_update_without_touching_fields(self):
		self._apply(_manifest())
		item = self._plan(_manifest(description="Now described"))["items"][0]
		self.assertEqual([c["field"] for c in item["changes"]], ["description"])
		self.assertTrue(self._apply(_manifest(description="Now described"))["applied"])
		self.assertEqual(frappe.db.get_value("Huf Data Table", {"table_name": NAME}, "description"), "Now described")

	def test_removing_or_retyping_a_field_is_plan_only_unless_allowed(self):
		self._apply(_manifest())
		frappe.get_doc({"doctype": DOCTYPE, "customer_phone": "971500000002", "slot": "10 AM"}).insert(ignore_permissions=True)
		smaller = [f for f in FIELDS if f["fieldname"] != "slot"]
		plan = self._plan(_manifest(fields=smaller))
		item = plan["items"][0]
		self.assertEqual((item["action"], plan["ok"]), ("error", False))
		issue = item["issues"][0]
		self.assertEqual((issue["code"], issue["severity"], issue["path"]), ("data_table.destructive", "error", "/spec/fields/slot"))
		self.assertRegex(issue["message"], r"\d+ record")
		res = self._apply(_manifest(fields=smaller))
		self.assertFalse(res["applied"])
		self.assertIn("slot", self._fieldnames())  # nothing was dropped
		retyped = [dict(f, fieldtype="Int") if f["fieldname"] == "slot" else f for f in FIELDS]
		self.assertEqual(self._plan(_manifest(fields=retyped))["items"][0]["issues"][0]["path"], "/spec/fields/slot")
		allowed = self._plan(_manifest(fields=smaller, allow_destructive=True))
		self.assertTrue(allowed["ok"], allowed)
		self.assertEqual(allowed["items"][0]["issues"][0]["severity"], "warning")
		self.assertEqual(allowed["items"][0]["changes"][0]["removed"], ["slot"])
		self.assertTrue(self._apply(_manifest(fields=smaller, allow_destructive=True))["applied"])
		self.assertNotIn("slot", self._fieldnames())

	def test_invalid_fields_and_fixed_naming_are_plan_issues(self):
		item = self._plan(_manifest(fields=[{"label": "Bad", "fieldtype": "Table"}]))["items"][0]
		self.assertEqual((item["action"], item["issues"][0]["code"], item["issues"][0]["path"]), ("error", "data_table.invalid", "/spec/fields"))
		reserved = self._plan(_manifest(fields=[{"fieldname": "owner", "label": "Owner", "fieldtype": "Data"}]))["items"][0]
		self.assertEqual(reserved["action"], "error")
		self._apply(_manifest())
		fixed = self._plan(_manifest(autoname_method="Hash"))["items"][0]
		self.assertEqual((fixed["action"], fixed["issues"][0]["code"]), ("error", "data_table.immutable"))

	def test_prune_deletes_an_empty_table_but_never_one_with_records(self):
		opts = {"bundle": "cfgdt/b", "prune": True}
		self.assertTrue(self._apply(_manifest(), **opts)["applied"])
		frappe.get_doc({"doctype": DOCTYPE, "customer_phone": "971500000003"}).insert(ignore_permissions=True)
		res = engine.apply([], opts=PlanOptions(**opts))
		self.assertFalse(res["applied"])
		self.assertEqual(res["items"][0]["error"]["code"], "data_table_not_empty")
		self.assertTrue(frappe.db.exists("DocType", DOCTYPE))
		frappe.db.delete(DOCTYPE)
		res = engine.apply([], opts=PlanOptions(**opts))
		self.assertTrue(res["applied"], res)
		self.assertFalse(frappe.db.exists("DocType", DOCTYPE))

	def test_a_channel_builder_service_user_can_create_and_change_tables(self):
		from huf.ai.permissions_api import create_service_user

		service_users.ensure_service_role()
		out = create_service_user(f"cfgdt-svc-{frappe.generate_hash(length=5)}", service_users.SERVICE_ROLE)
		self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.db.delete("Huf API Key", {"owner": out["user"]}),
			frappe.db.delete("Huf User Role", {"user": out["user"]}), frappe.delete_doc("User", out["user"], force=True, ignore_permissions=True)))
		frappe.db.commit()
		frappe.set_user(out["user"])
		self.assertNotIn("System Manager", frappe.get_roles())
		res = self._apply(_manifest())
		self.assertTrue(res["applied"], res)
		more = FIELDS + [{"fieldname": "notes", "label": "Notes", "fieldtype": "Small Text"}]
		res = self._apply(_manifest(fields=more))
		self.assertTrue(res["applied"], res)
		frappe.set_user("Administrator")
		self.assertIn("notes", self._fieldnames())

	def test_a_user_without_the_capability_is_refused(self):
		email = "cfgdt-nobody@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Nobody", "send_welcome_email": 0}).insert(ignore_permissions=True)
			self.addCleanup(lambda: (frappe.set_user("Administrator"), frappe.delete_doc("User", email, force=True, ignore_permissions=True)))
		frappe.db.commit()
		frappe.set_user(email)
		item = self._plan(_manifest())["items"][0]
		self.assertEqual((item["action"], item["error"]["code"]), ("error", "authorization_failed"))
