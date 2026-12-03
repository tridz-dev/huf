"""T05-PR13: custom field ``node_id`` on Comment, used by flow node-level comments. Idempotent."""

import frappe


def execute():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	if frappe.get_meta("Comment").has_field("node_id"):
		return
	create_custom_fields(
		{
			"Comment": [
				{
					"fieldname": "node_id",
					"label": "Flow Node ID",
					"fieldtype": "Data",
					"insert_after": "reference_name",
					"read_only": 1,
					"no_copy": 1,
					"hidden": 1,
				}
			]
		},
		ignore_validate=True,
	)
	frappe.db.commit()
