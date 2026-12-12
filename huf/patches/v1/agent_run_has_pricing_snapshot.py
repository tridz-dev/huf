import frappe


def execute():
	"""Flag runs that already store a price snapshot so lists need not load it."""
	if not frappe.db.has_column("Agent Run", "has_pricing_snapshot"):
		return
	frappe.db.sql(
		"UPDATE `tabAgent Run` SET has_pricing_snapshot = 1"
		" WHERE pricing_snapshot IS NOT NULL AND pricing_snapshot != '' AND IFNULL(has_pricing_snapshot, 0) = 0"
	)
