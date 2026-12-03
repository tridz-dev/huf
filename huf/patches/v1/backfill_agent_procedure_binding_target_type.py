import frappe


def execute():
	"""T05-PR6: existing bindings are Agent Procedure bindings (idempotent)."""
	if not frappe.db.has_column("Agent Procedure Binding", "target_type"):
		return
	frappe.db.sql(
		"update `tabAgent Procedure Binding` set target_type='Agent Procedure' "
		"where target_type is null or target_type=''"
	)
