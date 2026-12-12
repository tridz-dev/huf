"""Give a generated app its icons in the desk: workspace, sidebar rows and desktop icon.

The computed sidebar leaves DocType rows without an icon and draws the module with the generic
default, so the build writes a Sidebar for the module (when this Frappe has one) with an icon on
every row, plus a Desktop Icon on sites that show the icon grid. It never touches the Huf sidebar.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import frappe

from huf.ai.deskai.app_builder import icons
from huf.ai.deskai.app_builder.home_parts import _is_relative_report, display_label


def sidebar_items(blueprint: dict[str, Any]) -> list[dict[str, Any]]:
	"""Home, one row per DocType and one per report, each with its icon."""
	title = blueprint["title"]
	picked = icons.blueprint_icons(blueprint)
	items = [{"type": "Link", "label": "Home", "link_type": "Workspace", "link_to": title, "icon": picked["home"]}]
	for row in blueprint["doctypes"]:
		items.append(
			{
				"type": "Link",
				"label": display_label(row["name"], "DocType"),
				"link_type": "DocType",
				"link_to": row["name"],
				"icon": picked["doctypes"][row["name"]],
			}
		)
	for report in blueprint["reports"]:
		item = {"type": "Link", "label": display_label(report["name"]), "icon": picked["reports"][report["name"]]}
		if _is_relative_report(report):
			item |= {"link_type": "URL", "url": "/desk/huf_relative_report?" + urlencode({"report_id": report["name"]})}
		else:
			item |= {"link_type": "Report", "link_to": report["name"]}
		items.append(item)
	return items


def save_sidebar(blueprint: dict[str, Any]) -> None:
	if not frappe.db.exists("DocType", "Sidebar") or frappe.db.exists("Sidebar", blueprint["title"]):
		return
	doc = frappe.get_doc(
		{
			"doctype": "Sidebar",
			"title": blueprint["title"],
			"module": blueprint["title"],
			"header_icon": icons.app_icon(blueprint),
			"items": sidebar_items(blueprint),
		}
	)
	# A Sidebar is app content that Frappe only lets developer mode edit; a site-created module's own
	# sidebar is a system write, the same way an import writes one.
	previous = frappe.flags.in_import
	frappe.flags.in_import = True
	try:
		doc.insert(ignore_permissions=True)
	finally:
		frappe.flags.in_import = previous


def save_desktop_icon(blueprint: dict[str, Any]) -> None:
	"""A grid icon for the workspace, only on sites whose desktop is the icon grid."""
	from frappe.desk.doctype.desktop_settings.desktop_settings import is_desktop_icons_page

	title = blueprint["title"]
	if not is_desktop_icons_page() or frappe.db.exists("Desktop Icon", title):
		return
	link_type = "Workspace Sidebar" if "Workspace Sidebar" in _options("Desktop Icon", "link_type") else "Workspace"
	doc = frappe.new_doc("Desktop Icon")
	doc.update(
		{
			"label": title,
			"icon_type": "Link",
			"link_type": link_type,
			"link_to": title,
			"icon": icons.app_icon(blueprint),
			"bg_color": icons.COLOR,
			"standard": 0,
		}
	)
	doc.flags.in_import = True  # keep Desktop Icon.on_update from exporting a file into an app
	doc.insert(ignore_permissions=True, ignore_links=True)


def _options(doctype: str, fieldname: str) -> list[str]:
	return (frappe.get_meta(doctype).get_field(fieldname).options or "").split("\n")


def apply_shell_icons(blueprint: dict[str, Any]) -> None:
	"""Cosmetic and idempotent: a failure is logged, never fails the build."""
	for step in (save_sidebar, save_desktop_icon):
		try:
			step(blueprint)
		except Exception:  # noqa: BLE001
			frappe.log_error(title=f"App builder icons: {step.__name__} failed")
