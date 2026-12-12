import frappe


def execute():
	"""Models on Automatic (or blank) inherit from the provider, then the global default.

	Both default to Automatic, so no run is priced differently. Custom and explicit
	list choices are untouched. Safe to re-run: converted models no longer match.
	"""
	if not frappe.db.has_column("AI Model", "price_source"):
		return
	where = (
		"(price_source = 'Automatic' OR price_source IS NULL OR price_source = '')"
		" AND IFNULL(use_custom_pricing, 0) = 0"
	)
	count = frappe.db.sql(f"SELECT COUNT(*) FROM `tabAI Model` WHERE {where}")[0][0]
	if count:
		frappe.db.sql(f"UPDATE `tabAI Model` SET price_source = 'Use provider default' WHERE {where}")
	frappe.logger("huf").info(f"ai_model_price_source_inherit: converted {count} AI Model rows to inherit")
	print(f"ai_model_price_source_inherit: converted {count} AI Model rows")
	try:
		from huf.ai.cost_calculator.lookup import clear_price_caches

		clear_price_caches()
	except Exception:
		frappe.clear_cache()
