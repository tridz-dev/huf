from frappe.model.document import Document


class AgentRunAnalyticsRollup(Document):
    pass


def on_doctype_update():
	from huf.db_indexes import ensure_index

	ensure_index(
		"Agent Run Analytics Rollup",
		["granularity", "bucket_start", "dimension_key"],
		"idx_agent_run_rollup_unique",
		unique=True,
	)
	ensure_index("Agent Run Analytics Rollup", ["granularity", "bucket_start"], "idx_agent_run_rollup_window")
