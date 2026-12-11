from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from huf.ai.knowledge.api import agent_sources


def link(name, mode="Optional", enabled=1):
	return SimpleNamespace(knowledge_source=name, enabled=enabled, mode=mode)


class TestAgentSources(TestCase):
	def test_filters_names_and_skill_provenance(self):
		agent = Mock(name="Agent")
		agent.name = "agent"
		agent.get.return_value = [
			link("shared", "Mandatory"), link("disabled", enabled=0), link("private-source"),
		]
		private = Mock()
		private.name = "private-skill"
		private.get.return_value = [link("shared"), link("inherited"), link("private-source")]
		public = Mock()
		public.name = "visible-skill"
		public.get.return_value = [link("visible-source")]

		def permitted(doctype, action, *, doc):
			self.assertEqual(action, "read")
			if doctype == "Skill":
				return doc is public
			self.assertEqual(doctype, "Knowledge Source")
			return doc != "private-source"

		with (
			patch.object(frappe, "get_doc", return_value=agent),
			patch.object(frappe, "has_permission", side_effect=permitted),
			patch.object(agent_sources, "get_agent_skills", return_value=[private, public]),
		):
			self.assertEqual(agent_sources.get_agent_known_sources("agent"), [
				{"name": "shared", "mode": "Mandatory"},
				{"name": "inherited", "mode": "Optional"},
				{"name": "visible-source", "mode": "Optional", "via": "visible-skill"},
			])
		agent.check_permission.assert_called_once_with("read")

	def test_denied_agent_stops_before_reading_links(self):
		agent = Mock()
		agent.check_permission.side_effect = frappe.PermissionError
		with (
			patch.object(frappe, "get_doc", return_value=agent),
			patch.object(agent_sources, "get_agent_skills") as skills,
			self.assertRaises(frappe.PermissionError),
		):
			agent_sources.get_agent_known_sources("agent")
		agent.get.assert_not_called()
		skills.assert_not_called()
