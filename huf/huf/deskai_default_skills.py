# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Attach the Studio and Builder skills and the ERPNext setup playbook to the DeskAI default agent.

Runs on every migrate (after the skills sync and the DeskAI settings migration). Each skill is
attached once per agent: a site default records that it was offered, so a user who later detaches
a skill from the agent does not get it back. Attached as Optional with auto_load on, which makes
the skill's instructions part of the agent's prompt (see huf.ai.skills.auto_load).
"""

import frappe

logger = frappe.logger("huf")

DEFAULT_DESKAI_SKILLS = ("huf_studio", "erpnext_setup_playbook", "huf_builder")
# A skill that only helps when another app is there is offered once this DocType exists.
REQUIRED_DOCTYPE = {"huf_builder": "Builder Page"}


def _marker(skill, agent):
	return f"huf_deskai_default_skill:{skill}:{agent}"


def pending_skills(attached, offered, skills=DEFAULT_DESKAI_SKILLS):
	"""Skills to attach: not already on the agent and not offered before."""
	return [s for s in skills if s not in attached and s not in offered]


def _usable(skill):
	needs = REQUIRED_DOCTYPE.get(skill)
	return bool(frappe.db.exists("Skill", skill)) and (not needs or bool(frappe.db.exists("DocType", needs)))


def attach_default_deskai_skills():
	"""Attach the default skills to the DeskAI default agent. Returns the skills attached."""
	agent_name = frappe.db.get_single_value("Huf DeskAI Settings", "default_agent")
	if not agent_name or not frappe.db.exists("Agent", agent_name):
		return []

	attached = set(frappe.get_all("Agent Skill", filters={"parent": agent_name}, pluck="skill"))
	offered = {s for s in DEFAULT_DESKAI_SKILLS if frappe.db.get_default(_marker(s, agent_name))}
	# A skill that is not installed or not usable yet is retried on the next migrate.
	todo = [s for s in pending_skills(attached, offered) if _usable(s)]
	if not todo:
		return []

	agent = frappe.get_doc("Agent", agent_name)
	for skill in todo:
		agent.append("agent_skill", {"skill": skill, "mode": "Optional", "auto_load": 1})
	agent.save(ignore_permissions=True)
	for skill in todo:
		frappe.db.set_default(_marker(skill, agent_name), "1")
	logger.info(f"Attached default skills {todo} to DeskAI agent '{agent_name}'")
	return todo


def after_migrate():
	try:
		attach_default_deskai_skills()
	except Exception as e:
		logger.warning(f"Failed to attach default DeskAI skills: {e!s}")
