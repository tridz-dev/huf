"""Knowledge source summaries for the agent knowledge chips."""

import frappe

from huf.ai.skills.loader import get_agent_skills


@frappe.whitelist(methods=["GET"])
def get_agent_known_sources(agent: str) -> list[dict[str, str]]:
	doc = frappe.get_doc("Agent", agent)
	doc.check_permission("read")

	sources = {}
	for row in doc.get("agent_knowledge", []):
		if row.enabled != 0:
			_add_visible_source(sources, row)
	for skill in get_agent_skills(doc.name):
		via = skill.name if frappe.has_permission("Skill", "read", doc=skill) else None
		for row in skill.get("skill_knowledge", []):
			_add_visible_source(sources, row, via)
	return list(sources.values())


def _add_visible_source(sources, row, via=None):
	name = row.knowledge_source
	if not name or name in sources or not frappe.has_permission("Knowledge Source", "read", doc=name):
		return
	summary = {"name": name, "mode": row.mode}
	if via:
		summary["via"] = via
	sources[name] = summary
