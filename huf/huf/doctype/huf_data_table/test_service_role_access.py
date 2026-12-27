"""The Channel Builder Service role can read the rows and counts of the tables it makes (Q-24)."""

import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.service_access.service_users import create_service_user, ensure_service_role
from huf.huf.doctype.huf_data_table.api import (
	create_data_table,
	delete_data_table,
	get_table_record_counts,
	get_table_records,
)
from huf.huf.doctype.huf_data_table.permissions import _backing_role, sync_data_table_permissions
from huf.huf.doctype.huf_data_table.rows import bulk_insert_rows


class TestServiceRoleAccess(IntegrationTestCase):
	TABLE = f"Svc Access {uuid.uuid4().hex[:8]}"
	DT = f"HF {TABLE}"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		ensure_service_role()
		cls.registry = create_data_table(table_name=cls.TABLE, fields=[{"label": "Title", "fieldtype": "Data"}])["data"]["name"]
		bulk_insert_rows(cls.DT, [{"title": "a"}, {"title": "b"}])
		cls.user = create_service_user(f"svc-access-{uuid.uuid4().hex[:6]}", "Channel Builder Service")["user"]
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		delete_data_table(cls.registry)
		frappe.delete_doc("User", cls.user, force=True, ignore_permissions=True)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_the_service_role_gets_its_own_docperm_row(self):
		rows = {(p.role, p.if_owner): p for p in frappe.get_doc("DocType", self.DT).permissions}
		row = rows[("Channel Builder Service", 0)]
		self.assertEqual((row.read, row.write, row.create, row.delete), (1, 1, 1, 1))  # view_all, edit_all and create

	def test_built_in_roles_are_unchanged_and_a_shared_backing_role_is_never_widened(self):
		self.assertEqual(_backing_role("Huf Viewer"), "Huf Viewer")
		self.assertIsNone(_backing_role("Nonexistent Role"))
		frappe.get_doc({"doctype": "Huf Role", "role_name": "Svc Shares Viewer", "frappe_role": "Huf Viewer", "role_weight": 5,
			"permissions": [{"capability": "data.records.edit_all"}]}).insert(ignore_permissions=True)
		self.addCleanup(lambda: frappe.delete_doc("Huf Role", "Svc Shares Viewer", force=True, ignore_permissions=True))
		self.assertIsNone(_backing_role("Svc Shares Viewer"))
		sync_data_table_permissions()
		self.assertFalse(any(p.write for p in frappe.get_doc("DocType", self.DT).permissions if p.role == "Huf Viewer"))

	def test_the_service_user_reads_rows_and_counts(self):
		frappe.set_user(self.user)
		self.assertEqual(get_table_records(self.DT)["total"], 2)
		self.assertEqual(get_table_record_counts([self.registry]), {self.registry: 2})
		self.assertEqual(get_table_record_counts([self.DT]), {self.DT: 2})  # the generated name works too

	def test_an_unknown_table_is_an_error_not_a_zero(self):
		with self.assertRaises(frappe.DoesNotExistError):
			get_table_record_counts([self.registry, "No such table"])
