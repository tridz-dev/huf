"""Unpublish skills that were published before the MCP-origin publishing rules existed.

A skill imported from an MCP server must never be served back over MCP, and one converted to a
local skill may be only after a System Manager confirmed it and its text was rewritten. Rows that
were flagged ``publish_over_mcp`` before those rules fail only on their next save, so this clears
the flag on every one that does not meet them. Nothing else about the skill changes, each gets a
comment, and re-running finds nothing left to do.
"""

import frappe

from huf.ai.skills.publishing.validate import converted_blockers, is_converted

SKILL = "Skill"


def execute():
	if not frappe.db.exists("DocType", SKILL) or not frappe.db.has_column(SKILL, "publish_over_mcp"):
		return
	for name in frappe.get_all(SKILL, filters={"publish_over_mcp": 1}, pluck="name", limit_page_length=0):
		doc = frappe.get_doc(SKILL, name)
		if doc.source_type == "MCP":
			reason = "it was imported from an MCP server"
		elif is_converted(doc) and converted_blockers(doc):
			reason = "it was converted from an MCP import and has not been confirmed and rewritten"
		else:
			continue
		frappe.db.set_value(SKILL, name, "publish_over_mcp", 0, update_modified=False)
		doc.add_comment("Info", f"No longer published over MCP: {reason}.")
