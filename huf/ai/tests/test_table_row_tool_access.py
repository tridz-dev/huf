"""The Data Table row tools open by capability, not only for builder roles (Q-45)."""

import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.service_access.service_users import create_service_user, ensure_service_role
from huf.ai.tools.builder import add_table_row, delete_table_row, list_table_rows, update_table_row
from huf.huf.doctype.huf_data_table.api import create_data_table, delete_data_table
from huf.huf.doctype.huf_data_table.rows import bulk_insert_rows


class TestTableRowToolAccess(IntegrationTestCase):
	TABLE = f"Row Tools {uuid.uuid4().hex[:8]}"
	DT = f"HF {TABLE}"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		ensure_service_role()
		cls.registry = create_data_table(table_name=cls.TABLE, fields=[{"label": "Title", "fieldtype": "Data"}])["data"]["name"]
		bulk_insert_rows(cls.DT, [{"title": "a"}, {"title": "b"}])
		cls.service = create_service_user(f"rowtools-{uuid.uuid4().hex[:6]}", "Channel Builder Service")["user"]
		cls.runner = f"rowtools-runner-{uuid.uuid4().hex[:6]}@example.com"
		user = frappe.get_doc({"doctype": "User", "email": cls.runner, "first_name": "Runner", "send_welcome_email": 0})
		user.insert(ignore_permissions=True)
		user.add_roles("Huf Gateway User")  # agent.use only: no data capability
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		delete_data_table(cls.registry)
		for name in (cls.service, cls.runner):
			frappe.delete_doc("User", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_the_service_preset_reads_and_writes_rows_without_a_builder_role(self):
		frappe.set_user(self.service)
		self.assertFalse({"System Manager", "Huf Manager"} & set(frappe.get_roles()))
		listed = list_table_rows(self.TABLE, filters={"title": "a"})
		self.assertEqual(listed["total"], 1)
		row = add_table_row(self.TABLE, {"title": "c"}, confirm=True)["row"]
		self.assertTrue(update_table_row(self.TABLE, row, {"title": "c2"}, confirm=True)["updated"])
		self.assertTrue(delete_table_row(self.TABLE, row, confirm=True)["deleted"])

	def test_a_user_without_a_data_capability_is_refused(self):
		frappe.set_user(self.runner)
		with self.assertRaises(frappe.PermissionError):
			list_table_rows(self.TABLE)
		with self.assertRaises(frappe.PermissionError):
			add_table_row(self.TABLE, {"title": "x"}, confirm=True)

	def test_builder_roles_keep_working(self):
		self.assertEqual(list_table_rows(self.registry)["total"], 2)
