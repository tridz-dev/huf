import frappe


def execute():
	"""Models that used custom prices keep them: set Price Source to Custom."""
	if not frappe.db.has_column("AI Model", "price_source"):
		return
	frappe.db.sql(
		"""
		UPDATE `tabAI Model`
		SET price_source = 'Custom'
		WHERE use_custom_pricing = 1 AND (price_source IS NULL OR price_source != 'Custom')
		"""
	)
