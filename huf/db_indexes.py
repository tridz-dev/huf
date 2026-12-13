"""Idempotent index helpers for ``on_doctype_update`` hooks.

A fresh install marks patches as executed without running them, so indexes that exist only in a
patch are missing on new sites. Doctype hooks run on install and on every migrate and fix that.
"""

import frappe


def index_exists(doctype, name):
	return bool(frappe.db.sql(f"SHOW INDEX FROM `tab{doctype}` WHERE Key_name = %s", (name,)))


def ensure_index(doctype, fields, name, unique=False):
	"""Create the index when missing. Never fails a migrate: existing data that violates a unique
	key is logged and left for the matching patch or an operator to repair."""
	if index_exists(doctype, name):
		return
	try:
		if unique:
			frappe.db.add_unique(doctype, fields, name)
		else:
			frappe.db.add_index(doctype, fields, name)
	except Exception as error:
		if "Duplicate key name" in str(error):
			return
		frappe.log_error(title=f"Could not create index {name} on {doctype}", message=str(error))
