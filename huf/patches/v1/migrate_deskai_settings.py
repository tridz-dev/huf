"""Take a non-destructive snapshot of legacy DeskAI settings and import preferences."""

import json

import frappe


LEGACY_DOCTYPE = "DeskAI Settings"
SETTINGS_DOCTYPE = "Huf DeskAI Settings"
LEGACY_FIELDS = ("enabled", "toggle_position", "toggle_style", "default_agent")
LEGACY_TOOL_CAPABILITIES = {
	"navigate": "navigate",
	"db_get_doc": "record_read",
	"db_get_list": "record_read",
	"db_get_value": "record_read",
	"render_frappe_list": "list_read",
	"render_frappe_report": "report_read",
	"run_report": "report_read",
	"form_fill": "record_draft",
	"form_save": "record_save",
	"add_comment": "comment_create",
}
LEGACY_DEFAULT_CAPABILITIES = ["navigate", "record_read", "list_read", "report_read"]


def execute():
	"""Snapshot/import once; never edit or delete the legacy singleton or its rows."""
	if not frappe.db.exists("DocType", SETTINGS_DOCTYPE):
		return

	settings = frappe.get_single(SETTINGS_DOCTYPE)
	if settings.legacy_snapshot_taken:
		return

	if not frappe.db.exists("DocType", LEGACY_DOCTYPE):
		return

	if not _legacy_singleton_exists():
		# Keep polling from after_migrate: an admin may create legacy settings later.
		if settings.cutover_status != "Cutover Required":
			settings.cutover_status = "Cutover Required"
			settings.save(ignore_permissions=True)
		return

	snapshot = _snapshot_legacy_settings()
	settings.legacy_snapshot = json.dumps(snapshot, sort_keys=True)
	settings.legacy_snapshot_taken = 1

	if legacy_exists:
		_import_preferences(settings, snapshot)
		settings.cutover_status = "Cutover Required"

	settings.save(ignore_permissions=True)


def _legacy_singleton_exists():
	if not frappe.db.exists("DocType", LEGACY_DOCTYPE):
		return False
	return bool(
		frappe.db.sql(
			"select 1 from `tabSingles` where doctype = %s limit 1", LEGACY_DOCTYPE
		)
	)


def _snapshot_legacy_settings():
	values = frappe.db.sql(
		"select field, value from `tabSingles` where doctype = %s and field in %s",
		(LEGACY_DOCTYPE, LEGACY_FIELDS),
		as_dict=True,
	)
	legacy = {row.field: row.value for row in values}
	tools = frappe.db.get_all(
		"DeskAI Enabled Tool",
		filters={"parent": LEGACY_DOCTYPE, "parenttype": LEGACY_DOCTYPE},
		fields=["tool"],
		order_by="idx asc",
	)
	legacy["enabled_tools"] = [row.tool for row in tools if row.tool]
	legacy["exists"] = True
	return legacy


def _import_preferences(settings, snapshot):
	if "enabled" in snapshot and snapshot["enabled"] is not None:
		settings.enabled = int(snapshot["enabled"] or 0)
	if snapshot.get("default_agent"):
		settings.default_agent = snapshot["default_agent"]
	if snapshot.get("toggle_position"):
		settings.launcher_position = _position(snapshot["toggle_position"])
	if snapshot.get("toggle_style") in ("Icon Only", "Icon + Label"):
		settings.launcher_style = snapshot["toggle_style"]

	selected = snapshot.get("enabled_tools") or []
	if selected:
		capabilities = sorted(
			{LEGACY_TOOL_CAPABILITIES[name] for name in selected if name in LEGACY_TOOL_CAPABILITIES}
		)
	else:
		# Legacy empty means all DeskAI tools. Import only the bounded read/navigation set.
		capabilities = LEGACY_DEFAULT_CAPABILITIES[:]
	settings.allowed_actions = json.dumps(capabilities)


def _position(value):
	if value == "Right Middle (vertical tab)":
		return "Right Middle"
	return value if value in {"Bottom Right", "Bottom Left", "Right Middle", "Top Right"} else "Bottom Right"
