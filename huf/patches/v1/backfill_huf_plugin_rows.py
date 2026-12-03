import frappe


def execute():
	"""Create HUF Plugin rows (synthesised manifests) for already-seeded apps.

	Idempotent (upserts by plugin id) and tolerant per app. Runs regardless of
	the ``huf_plugin_registry_enabled`` flag so the registry is accurate when
	the flag is later turned on.
	"""
	frappe.reload_doc("huf", "doctype", "huf_plugin_item")
	frappe.reload_doc("huf", "doctype", "huf_plugin")
	from huf.ai.plugins.lifecycle import sync_app_plugins

	for app in frappe.get_installed_apps():
		if app == "huf":
			continue
		try:
			sync_app_plugins(app, force=True)
		except Exception:
			frappe.log_error(title="HUF Plugin Backfill", message=frappe.get_traceback())
