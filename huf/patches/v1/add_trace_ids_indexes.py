import frappe

# search_index on trace_id creates the index on migrate for new installs; this patch makes sure
# existing sites have it too. Index only, no backfill. add_index skips an existing index name.
TRACED_DOCTYPES = ("Agent Run", "Agent Flow Run", "Agent Tool Call", "Agent Procedure Run")


def execute():
	for doctype in TRACED_DOCTYPES:
		frappe.reload_doctype(doctype)
		if frappe.db.has_column(doctype, "trace_id"):
			frappe.db.add_index(doctype, ["trace_id"], index_name="trace_id")
