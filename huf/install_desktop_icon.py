# Copyright (c) 2025, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Desktop Icon setup for the Huf app (called from ``huf.install``)."""

import frappe

logger = frappe.logger("huf")


def _resolve_workspace_link_type():
	"""Return the Desktop Icon link_type that routes to a workspace sidebar.

	Frappe 16.62+ keeps "Workspace Sidebar" as an inert select option: its link_to is a
	Dynamic Link to an archived doctype that holds no "Huf" record, so the icon must be
	written with ignore_links. Older v16 builds only accept "Workspace". Pick from the
	options the Desktop Icon doctype actually offers instead of probing for a "Huf" row.
	"""
	options = (frappe.get_meta("Desktop Icon").get_field("link_type").options or "").split("\n")
	for link_type in ("Workspace Sidebar", "Workspace"):
		if link_type in options:
			return link_type
	return None


def _setup_desktop_icon_as_workspace():
	from frappe.desk.doctype.desktop_settings.desktop_settings import is_desktop_icons_page

	# Apps-mode sites draw the home grid from add_to_apps_screen and hold no icon rows.
	if not is_desktop_icons_page():
		return

	link_type = _resolve_workspace_link_type()
	if not link_type:
		logger.warning("huf: no resolvable workspace link target; skipping desktop icon")
		return

	# Delete the App icon (External type) - we want Workspace Sidebar instead
	app_icons = frappe.get_all(
		"Desktop Icon",
		filters={"label": "Huf", "icon_type": "App", "app": "huf"},
		pluck="name",
	)
	for name in app_icons:
		frappe.delete_doc("Desktop Icon", name, force=True)
		frappe.db.commit()

	# Ensure the Huf workspace icon exists and is visible (Workspace Sidebar type)
	workspace_icon = frappe.db.exists(
		"Desktop Icon",
		{"label": "Huf", "icon_type": "Link"},
	)
	if workspace_icon:
		doc = frappe.get_doc("Desktop Icon", workspace_icon)
		doc.link_type = link_type
		doc.link_to = "Huf"
		doc.hidden = 0
		doc.parent_icon = None
		doc.standard = 1
		doc.logo_url = "/assets/huf/Images/huf.png"
		doc.flags.in_import = True  # keep Desktop Icon.on_update from exporting a file into the app
		doc.save(ignore_links=True)
	else:
		# Create if workspace icon doesn't exist (e.g. workspace created later)
		workspace = frappe.db.get_value("Workspace", "Huf", ["name", "icon"], as_dict=True)
		if workspace:
			icon = frappe.new_doc("Desktop Icon")
			icon.label = "Huf"
			icon.icon_type = "Link"
			icon.link_type = link_type
			icon.link_to = "Huf"
			icon.icon = workspace.get("icon") or "bot"
			icon.standard = 1
			icon.logo_url = "/assets/huf/Images/huf.png"
			icon.flags.in_import = True
			icon.insert(ignore_links=True)

	frappe.db.commit()
