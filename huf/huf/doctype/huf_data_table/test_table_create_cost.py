"""Q-46: creating a data table saves only its own DocType, with the permissions a sync would write."""

import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.huf.doctype.huf_data_table import permissions
from huf.huf.doctype.huf_data_table.api import create_data_table, delete_data_table


class TestTableCreateCost(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		tag = uuid.uuid4().hex[:8]
		self.made = []
		self.first = self._create(f"Cost A {tag}")
		self.addCleanup(self._cleanup)

	def _create(self, name):
		registry = create_data_table(table_name=name, fields=[{"label": "Title", "fieldtype": "Data"}])["data"]
		self.made.append(registry["name"])
		frappe.db.commit()
		return registry

	def _cleanup(self):
		frappe.set_user("Administrator")
		for name in self.made:
			delete_data_table(name)
		frappe.db.commit()

	def test_other_tables_are_not_saved_again_and_rows_match_a_sync(self):
		before = frappe.db.get_value("DocType", self.first["doctype_name"], "modified")
		second = self._create(f"Cost B {uuid.uuid4().hex[:8]}")
		self.assertEqual(frappe.db.get_value("DocType", self.first["doctype_name"], "modified"), before)
		rows = permissions._perm_rows(frappe.get_doc("DocType", second["doctype_name"]).permissions)
		self.assertEqual(rows, permissions._perm_rows(permissions.table_permissions()))

	def test_a_sync_with_nothing_to_change_saves_nothing(self):
		before = frappe.db.get_value("DocType", self.first["doctype_name"], "modified")
		permissions.sync_data_table_permissions()
		self.assertEqual(frappe.db.get_value("DocType", self.first["doctype_name"], "modified"), before)

	def test_a_sync_still_repairs_a_table_whose_rows_drifted(self):
		dt = frappe.get_doc("DocType", self.first["doctype_name"])
		dt.set("permissions", [r for r in dt.permissions if r.role == "System Manager"])
		dt.save(ignore_permissions=True)
		permissions.sync_data_table_permissions()
		rows = permissions._perm_rows(frappe.get_doc("DocType", self.first["doctype_name"]).permissions)
		self.assertEqual(rows, permissions._perm_rows(permissions.table_permissions()))
