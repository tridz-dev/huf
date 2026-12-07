"""Huf's single home-grid Desktop Icon on Frappe v16 (icons-mode sites)."""

import frappe
from frappe.tests import IntegrationTestCase

from huf import install


class TestDesktopIconInstall(IntegrationTestCase):
	def test_link_type_resolves_from_doctype_options_without_a_sidebar_row(self):
		self.assertIn(install._resolve_workspace_link_type(), ("Workspace Sidebar", "Workspace"))

	def test_setup_leaves_exactly_one_visible_huf_icon_and_is_idempotent(self):
		from frappe.desk.doctype.desktop_settings.desktop_settings import is_desktop_icons_page

		if not is_desktop_icons_page():
			self.skipTest("site is in Apps mode and holds no Desktop Icon rows")
		for _ in range(2):
			install.setup_desktop_icon_as_workspace("huf")
		rows = frappe.get_all("Desktop Icon", filters={"label": "Huf"}, fields=["icon_type", "hidden"])
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].icon_type, "Link")
		self.assertFalse(rows[0].hidden)
