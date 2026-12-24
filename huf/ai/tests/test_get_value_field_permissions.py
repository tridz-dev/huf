"""The Get Value tool answers like Get Document: record and field permissions of the current user.

``HUF_TEST_SITE=<site> python -m pytest huf/ai/tests/test_get_value_field_permissions.py``
"""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.sdk_tools import handle_get_document, handle_get_value

DOCTYPE = "Huf Field Permission Test"
ROLE = "Huf Field Permission Reader"
READER = "huf-field-reader@example.com"
OUTSIDER = "huf-field-outsider@example.com"
RECORD = "field-permission-record"


def _drop():
	frappe.set_user("Administrator")
	frappe.db.commit()  # a fresh snapshot: deleting a user touches rows other sessions may have changed
	for email in (READER, OUTSIDER):
		if name := frappe.db.get_value("User", {"email": email}, "name"):
			frappe.delete_doc("User", name, force=True, ignore_permissions=True)
	frappe.delete_doc("DocType", DOCTYPE, force=True, ignore_permissions=True, ignore_missing=True)
	frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `tab{DOCTYPE}`")
	frappe.delete_doc("Role", ROLE, force=True, ignore_permissions=True, ignore_missing=True)
	frappe.db.commit()


class TestGetValueFieldPermissions(IntegrationTestCase):
	requires_site = True

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_drop()
		cls.addClassCleanup(_drop)

		def make(doctype, **fields):
			return frappe.get_doc({"doctype": doctype, **fields}).insert(ignore_permissions=True)

		make("Role", role_name=ROLE, desk_access=1)
		make(
			"DocType",
			name=DOCTYPE,
			module="Huf",
			custom=1,
			autoname="prompt",
			fields=[
				{"fieldname": "title", "fieldtype": "Data", "label": "Title"},
				{"fieldname": "salary", "fieldtype": "Data", "label": "Salary", "permlevel": 1},
			],
			permissions=[
				{"role": ROLE, "read": 1},
				{"role": "System Manager", "read": 1, "write": 1, "create": 1},
				{"role": "System Manager", "read": 1, "write": 1, "permlevel": 1},
			],
		)
		users = []
		for email, role in ((READER, ROLE), (OUTSIDER, "Huf User")):
			users.append(
				make("User", email=email, first_name="Huf", send_welcome_email=0, roles=[{"role": role}]).name
			)
		cls.reader, cls.outsider = users
		make(DOCTYPE, __newname=RECORD, title="Open", salary="90210")
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")

	def _get(self, fieldname, filters=RECORD, user=None, **kwargs):
		frappe.set_user(user or self.reader)
		return handle_get_value(doctype=DOCTYPE, filters=filters, fieldname=fieldname, **kwargs)

	def test_field_above_the_users_level_is_withheld(self):
		result = self._get("salary")
		self.assertFalse(result["success"], result)
		self.assertIn("salary", result["error"])
		self.assertNotIn("90210", frappe.as_json(result))
		# Get Document leaves the same field out.
		document = handle_get_document(document_id=RECORD, reference_doctype=DOCTYPE)
		self.assertNotIn("90210", frappe.as_json(document))

	def test_readable_fields_still_come_back(self):
		self.assertEqual(self._get("title")["value"], "Open")
		self.assertEqual(self._get("title", {"title": "Open"})["value"], "Open")
		result = self._get(["title", "salary", "name"])
		self.assertEqual(result["value"], ["Open", None, RECORD])
		self.assertEqual(result["withheld_fields"], ["salary"])

	def test_filter_does_not_reveal_a_withheld_field(self):
		match, miss = (self._get("title", {"salary": value}) for value in ("90210", "1"))
		self.assertFalse(match["success"], match)
		self.assertEqual(match, miss)
		self.assertFalse(self._get("title", [["salary", "=", "90210"]])["success"])

	def test_user_without_read_permission_is_refused(self):
		self.assertFalse(self._get("title", user=self.outsider)["success"])

	def test_users_with_the_level_and_unrestricted_tools_read_it(self):
		self.assertEqual(self._get("salary", user="Administrator")["value"], "90210")
		self.assertEqual(self._get("salary", ignore_permissions=True)["value"], "90210")

	def test_unknown_field_is_an_error(self):
		result = self._get("no_such_field")
		self.assertFalse(result["success"])
		self.assertIn("no_such_field", result["error"])
