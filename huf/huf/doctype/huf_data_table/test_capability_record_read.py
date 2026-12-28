"""Table rows are read by capability when no DocPerm gives the user that scope (Q-24).

DocPerm rows are derived only for Huf roles with a dedicated Frappe role. A user whose Huf role comes from a
stored Huf User Role without such a Frappe role holds ``data.records.view_all`` (or ``view_own``) and used to get
PermissionError from ``get_table_records``.
"""

import uuid

import frappe
from frappe.tests import IntegrationTestCase

from huf.huf.doctype.huf_data_table.api import create_data_table, delete_data_table, get_table_records
from huf.huf.doctype.huf_data_table.rows import bulk_insert_rows
from huf.permissions import HUF_ROLE_FRAPPE_ROLE_MAP, _bust_cache

_SUFFIX = uuid.uuid4().hex[:6]


def _role(name: str, capabilities: list[str]) -> str:
	frappe.get_doc({"doctype": "Huf Role", "role_name": name, "role_weight": 5,
		"permissions": [{"capability": c} for c in capabilities]}).insert(ignore_permissions=True)
	return name


def _user(tag: str, huf_role: str | None) -> str:
	email = f"q24-{tag}-{_SUFFIX}@example.com"
	user = frappe.get_doc({"doctype": "User", "email": email, "first_name": tag, "send_welcome_email": 0})
	user.flags.no_welcome_mail = True
	user.insert(ignore_permissions=True)
	frappe.db.delete("Huf User Role", {"user": email})
	frappe.db.delete("Has Role", {"parent": email, "role": ["in", list(HUF_ROLE_FRAPPE_ROLE_MAP.values())]})
	if huf_role:
		frappe.get_doc({"doctype": "Huf User Role", "user": email, "huf_role": huf_role, "enabled": 1}).insert(
			ignore_permissions=True)
	frappe.clear_cache(user=email)
	_bust_cache(email)
	return email


class TestCapabilityRecordRead(IntegrationTestCase):
	TABLE = f"Cap Read {_SUFFIX}"
	DT = f"HF {TABLE}"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.all_role = _role(f"Q24 All {_SUFFIX}", ["data.records.view_all"])
		cls.own_role = _role(f"Q24 Own {_SUFFIX}", ["data.records.view_own"])
		cls.none_role = _role(f"Q24 None {_SUFFIX}", ["agent.use"])
		cls.registry = create_data_table(table_name=cls.TABLE, fields=[{"label": "Title", "fieldtype": "Data"}])["data"]["name"]
		bulk_insert_rows(cls.DT, [{"title": "a"}, {"title": "b"}])
		cls.reader = _user("all", cls.all_role)
		cls.owner = _user("own", cls.own_role)
		cls.nobody = _user("none", cls.none_role)
		frappe.get_doc({"doctype": cls.DT, "title": "mine"}).insert(ignore_permissions=True)
		frappe.db.set_value(cls.DT, {"title": "mine"}, "owner", cls.owner)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		delete_data_table(cls.registry)
		for user in (cls.reader, cls.owner, cls.nobody):
			frappe.db.delete("Huf User Role", {"user": user})
			frappe.delete_doc("User", user, force=True, ignore_permissions=True)
		for role in (cls.all_role, cls.own_role, cls.none_role):
			frappe.delete_doc("Huf Role", role, force=True, ignore_permissions=True)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_the_users_hold_no_docperm_on_the_table(self):
		for user in (self.reader, self.owner):
			self.assertFalse(frappe.has_permission(self.DT, "read", user=user))

	def test_view_all_reads_every_row(self):
		frappe.set_user(self.reader)
		result = get_table_records(self.DT)
		self.assertEqual(result["total"], 3)
		self.assertEqual(sorted(r["title"] for r in result["items"]), ["a", "b", "mine"])

	def test_view_all_keeps_filters_and_search(self):
		frappe.set_user(self.reader)
		self.assertEqual(get_table_records(self.DT, filters=[["title", "=", "a"]])["total"], 1)
		self.assertEqual(get_table_records(self.DT, search="min")["total"], 1)

	def test_view_own_reads_only_own_rows(self):
		frappe.set_user(self.owner)
		result = get_table_records(self.DT)
		self.assertEqual(([r["title"] for r in result["items"]], result["total"]), (["mine"], 1))
		self.assertEqual(get_table_records(self.DT, filters='{"title": "a"}')["total"], 0)

	def test_no_read_capability_is_refused(self):
		frappe.set_user(self.nobody)
		with self.assertRaises(frappe.PermissionError):
			get_table_records(self.DT)

	def test_only_registered_tables_are_read_by_capability(self):
		frappe.set_user(self.reader)
		with self.assertRaises((frappe.DoesNotExistError, frappe.PermissionError)):
			get_table_records("Huf Settings")

	def test_docperm_holders_are_unchanged(self):
		self.assertEqual(get_table_records(self.DT)["total"], 3)  # Administrator, through DocPerm
