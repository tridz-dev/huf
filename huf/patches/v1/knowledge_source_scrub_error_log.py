"""Scrub known Knowledge Source secret values from Error Log rows that mention a Knowledge Source.

Runs after ``knowledge_source_move_secrets``. Only rows that contain a known secret are rewritten, so a re-run
changes nothing.
"""

import frappe

from huf.ai.knowledge.api.secret_scrub import scrub_text, secret_values
from huf.huf.doctype.knowledge_source.advanced_secrets import DOCTYPE, load_secrets

FIELDS = ("error", "method")


def execute():
	values: set[str] = set()
	for row in frappe.get_all(DOCTYPE, fields=["name", "advanced_config"]):
		values |= secret_values(load_secrets(row.name), row.advanced_config)
	if not values:
		return
	rows = frappe.get_all(
		"Error Log",
		filters=[["error", "like", f"%{DOCTYPE}%"]],
		or_filters=[["method", "like", f"%{DOCTYPE}%"]],
		fields=["name", *FIELDS],
		limit_page_length=0,
	)
	for row in rows:
		changes = {f: scrub_text(row.get(f), values) for f in FIELDS if row.get(f)}
		changes = {f: v for f, v in changes.items() if v != row.get(f)}
		if changes:
			frappe.db.set_value("Error Log", row.name, changes, update_modified=False)
