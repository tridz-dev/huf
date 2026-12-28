"""Deleting an Automation removes its triggers and keeps its run history (links orphaned).

Run: bench --site <site> run-tests --app huf --module huf.ai.automation.tests.test_automation_delete
"""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.automation import api
from huf.testing.factories import make_agent, make_agent_run, make_automation, make_automation_trigger


class TestAutomationDelete(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.agent = make_agent()
		self.automation = make_automation(agent=self.agent.name)

	def test_delete_removes_schedule_trigger(self):
		trigger = make_automation_trigger(
			automation=self.automation.name, trigger_type="Schedule", cron_expression="*/5 * * * *"
		)

		self.assertEqual(api.delete_automation(self.automation.name), {"success": True})

		self.assertFalse(frappe.db.exists("Automation", self.automation.name))
		self.assertFalse(frappe.db.exists("Automation Trigger", trigger.name))

	def test_delete_after_run_keeps_run_and_clears_link(self):
		make_automation_trigger(automation=self.automation.name)
		run = make_agent_run(agent=self.agent.name, automation=self.automation.name)
		self.automation.db_set("last_run", run.name)

		api.delete_automation(self.automation.name)

		self.assertFalse(frappe.db.exists("Automation", self.automation.name))
		self.assertTrue(frappe.db.exists("Agent Run", run.name))
		self.assertIsNone(frappe.db.get_value("Agent Run", run.name, "automation"))

	def test_active_automation_still_refuses_delete(self):
		trigger = make_automation_trigger(automation=self.automation.name)
		self.automation.db_set("status", "Active")

		with self.assertRaises(frappe.ValidationError):
			api.delete_automation(self.automation.name)

		self.assertTrue(frappe.db.exists("Automation Trigger", trigger.name))

	def test_archive_then_delete(self):
		trigger = make_automation_trigger(automation=self.automation.name)
		self.automation.db_set("status", "Active")

		api.archive_automation(self.automation.name)
		api.delete_automation(self.automation.name)

		self.assertFalse(frappe.db.exists("Automation Trigger", trigger.name))

	def test_generic_delete_refuses_active_automation(self):
		trigger = make_automation_trigger(automation=self.automation.name)
		self.automation.db_set("status", "Active")

		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc("Automation", self.automation.name)

		self.assertTrue(frappe.db.exists("Automation Trigger", trigger.name))

	def test_client_flow_archive_delete_trigger_then_delete(self):
		trigger = make_automation_trigger(automation=self.automation.name)
		self.automation.db_set("status", "Active")

		api.archive_automation(self.automation.name)
		api.delete_trigger(trigger.name)
		self.assertEqual(api.delete_automation(self.automation.name), {"success": True})

		self.assertFalse(frappe.db.exists("Automation", self.automation.name))
