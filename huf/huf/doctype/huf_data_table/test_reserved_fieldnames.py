"""Fieldnames that Frappe rejects on re-save (need a real bench; run with `bench run-tests`)."""

import re
import uuid
from pathlib import Path

import frappe
from frappe.model.document import Document
from frappe.tests import IntegrationTestCase

from huf.huf.doctype.huf_data_table.api import create_data_table, delete_data_table, update_data_table
from huf.huf.doctype.huf_data_table.validators import get_fieldname_clash, validate_and_prepare_fields

FRONTEND_RULES = "frontend/src/components/data-table/builder/fieldRules.ts"


class TestReservedFieldnames(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.table = f"Test Reserved {uuid.uuid4().hex[:8]}"

	def tearDown(self):
		name = frappe.db.get_value("Huf Data Table", {"table_name": self.table})
		if name:
			delete_data_table(name)

	def test_clashing_names_are_rejected(self):
		for field in (
			{"label": "Hook", "fieldtype": "Data"},
			{"fieldname": "Hook", "label": "Hook", "fieldtype": "Data"},
			{"fieldname": "HOOK", "label": "Hook", "fieldtype": "Data"},
			{"fieldname": "Name", "label": "Name", "fieldtype": "Data"},
			{"fieldname": "save", "label": "Save", "fieldtype": "Data"},
			{"fieldname": "ho.ok", "label": "Dotted", "fieldtype": "Data"},
			{"fieldname": "flags", "label": "Flags", "fieldtype": "Int"},
		):
			with self.subTest(field=field), self.assertRaises(frappe.ValidationError):
				validate_and_prepare_fields([field])

	def test_ordinary_and_layout_names_are_allowed(self):
		for fieldname in ("title", "status", "hook_field", "owner_email", "saved"):
			self.assertFalse(get_fieldname_clash(fieldname, "Data"), fieldname)
		self.assertFalse(get_fieldname_clash("hook", "Section Break"))

	def test_explicit_fieldnames_are_normalised(self):
		field = {"fieldname": "My.Title", "label": "Title", "fieldtype": "Data"}
		self.assertEqual(validate_and_prepare_fields([field])[0]["fieldname"], "mytitle")
		with self.assertRaises(frappe.ValidationError):
			validate_and_prepare_fields([field, {**field, "fieldname": "mytitle"}])

	def test_title_field_follows_normalised_fieldname(self):
		fields = [{"fieldname": "Subject", "label": "Subject", "fieldtype": "Data"}]
		name = create_data_table(table_name=self.table, fields=fields, title_field="Subject")["data"]["name"]
		self.assertEqual(frappe.get_meta(f"HF {self.table}").title_field, "subject")
		update_data_table(name, fields=fields)

	def test_created_table_can_be_saved_twice(self):
		fields = [{"label": "Hook field", "fieldtype": "Data"}]
		name = create_data_table(table_name=self.table, fields=fields)["data"]["name"]
		update_data_table(name, fields=fields)
		update_data_table(name, fields=fields)

	def test_existing_clashing_field_can_be_removed(self):
		keep = {"fieldname": "title", "label": "Title", "fieldtype": "Data"}
		name = create_data_table(table_name=self.table, fields=[keep])["data"]["name"]
		# Reproduce a table saved before this check: insert the column row directly.
		frappe.get_doc(
			{
				"doctype": "DocField",
				"parent": f"HF {self.table}",
				"parenttype": "DocType",
				"parentfield": "fields",
				"fieldname": "hook",
				"label": "Hook",
				"fieldtype": "Data",
				"idx": 2,
			}
		).db_insert()
		frappe.clear_cache(doctype=f"HF {self.table}")

		with self.assertRaises(frappe.ValidationError):
			update_data_table(name, fields=[keep, {"fieldname": "hook", "label": "Hook", "fieldtype": "Data"}])
		update_data_table(name, fields=[keep])
		update_data_table(name, fields=[keep])

	def test_frontend_list_covers_server_rules(self):
		path = Path(frappe.get_app_path("huf")).parent / FRONTEND_RULES
		if not path.exists():
			self.skipTest("frontend sources not available")
		block = re.search(r"RESERVED_FIELDNAMES[^`]*`([^`]*)`", path.read_text()).group(1)
		known = set(block.split())
		missing = [
			n for n in dir(Document) if not n.startswith("_") and get_fieldname_clash(n, "Data") and n not in known
		]
		self.assertEqual(missing, [])
