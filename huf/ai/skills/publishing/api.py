# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Whitelisted helpers for the Skill form: preview the SKILL.md a skill would publish."""

from __future__ import annotations

from typing import Any

import frappe

from huf.ai.skills.publishing.render import render_skill_md
from huf.ai.skills.publishing.validate import publish_blockers


@frappe.whitelist(methods=["GET"])
def preview_skill_md(skill: str) -> dict[str, Any]:
	"""The SKILL.md and frontmatter ``skill`` renders to, plus what still blocks publishing it.

	Read permission on the Skill itself is required; the preview shows nothing the user cannot
	already read on the record.
	"""
	# Before the lookup, so a user without Skill read cannot tell "missing" from "forbidden".
	frappe.has_permission("Skill", "read", throw=True)
	doc = frappe.get_doc("Skill", skill)
	doc.check_permission("read")
	text, frontmatter = render_skill_md(doc)
	return {
		"name": frontmatter["name"],
		"skill_md": text,
		"frontmatter": frontmatter,
		"blockers": publish_blockers(doc),
	}
