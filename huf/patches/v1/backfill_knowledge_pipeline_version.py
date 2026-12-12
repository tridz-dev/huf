import frappe


def execute():
	"""Stamp pipeline_version on existing Knowledge Sources. Idempotent.

	Inputs keep a blank hash (processed before the pipeline existed) and are
	never reported stale until reprocessed.
	"""
	frappe.reload_doc("huf", "doctype", "knowledge_pipeline_stage")
	frappe.reload_doc("huf", "doctype", "knowledge_source")
	frappe.reload_doc("huf", "doctype", "knowledge_input")
	from huf.ai.knowledge.pipeline.runner import source_pipeline_hash

	for name in frappe.get_all("Knowledge Source", pluck="name"):
		try:
			source = frappe.get_doc("Knowledge Source", name)
			value = source_pipeline_hash(source)
		except Exception:
			frappe.log_error(title=f"Knowledge pipeline backfill skipped {name}")
			continue
		if source.get("pipeline_version") != value:
			frappe.db.set_value("Knowledge Source", name, "pipeline_version", value, update_modified=False)
