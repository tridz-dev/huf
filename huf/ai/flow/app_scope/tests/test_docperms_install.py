"""The delegated flow grant (``huf_flow_app_access``) is synced when an app is installed, not only on migrate.

Run with:
    bench --site <site> run-tests --app huf --module huf.ai.flow.app_scope.tests.test_docperms_install
"""

from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.app_scope import docperms

ROLE = "HW-DP Install Editor"
SYNC = "huf.ai.flow.app_scope.docperms.sync_app_flow_docperms"
GRANT = {"huf": {"view": frozenset({ROLE}), "edit": frozenset({ROLE}), "test": frozenset(), "approve": frozenset()}}


def _rows():
	return frappe.get_all(
		"Custom DocPerm", filters={"parent": "Flow Definition", "role": ROLE, "permlevel": 0}, fields=["read", "write"]
	)


class TestDocpermsOnInstall(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		if not frappe.db.exists("Role", ROLE):
			frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		with mock.patch.object(docperms, "app_grants", return_value={}):
			docperms.sync_app_flow_docperms()

	def test_registered_for_app_install_and_migrate(self):
		self.assertIn(SYNC, frappe.get_hooks("after_app_install"))
		self.assertIn(SYNC, frappe.get_hooks("after_migrate"))

	def test_install_hook_call_grants_without_migrate(self):
		self.assertEqual(_rows(), [])
		with mock.patch.object(docperms, "app_grants", return_value=GRANT):
			# frappe.installer.install_app calls each after_app_install hook as fn(app_name)
			frappe.get_attr(SYNC)("some_app")
		self.assertEqual([(r.read, r.write) for r in _rows()], [(1, 1)])
