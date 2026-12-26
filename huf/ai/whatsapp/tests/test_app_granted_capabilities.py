"""Pure: an app's ``huf_role_capabilities`` hook grants only the narrow WhatsApp authoring capabilities."""

import unittest

from huf.permissions import APP_GRANTABLE_CAPABILITIES, CAPABILITIES, app_granted_capabilities


class TestAppGrantedCapabilities(unittest.TestCase):
	def test_grants_listed_capabilities_to_holders_of_the_role(self):
		hook = {"Loyalty Manager": ["whatsapp.templates.manage", "whatsapp.broadcasts.manage"]}
		self.assertEqual(
			app_granted_capabilities(["Loyalty Manager", "Desk User"], hook),
			["whatsapp.templates.manage", "whatsapp.broadcasts.manage"],
		)

	def test_other_roles_get_nothing(self):
		hook = {"Loyalty Manager": ["whatsapp.templates.manage"]}
		self.assertEqual(app_granted_capabilities(["Loyalty Analyst"], hook), [])
		self.assertEqual(app_granted_capabilities([], hook), [])

	def test_non_grantable_capabilities_are_ignored(self):
		hook = {"Loyalty Manager": ["system.integrations.manage", "agent.create", "flows.execute_code", "whatsapp.templates.manage"]}
		self.assertEqual(app_granted_capabilities(["Loyalty Manager"], hook), ["whatsapp.templates.manage"])

	def test_merged_hook_shapes(self):
		# Frappe merges each app's dict hook; values may arrive nested or as a single string.
		hook = {"A": [["whatsapp.templates.manage"], "whatsapp.templates.manage"], "B": "whatsapp.broadcasts.manage"}
		self.assertEqual(
			app_granted_capabilities(["A", "B"], hook), ["whatsapp.templates.manage", "whatsapp.broadcasts.manage"]
		)
		self.assertEqual(app_granted_capabilities(["A"], None), [])
		self.assertEqual(app_granted_capabilities(["A"], []), [])

	def test_grantable_set_is_declared(self):
		self.assertTrue(APP_GRANTABLE_CAPABILITIES <= set(CAPABILITIES))
		self.assertEqual(
			APP_GRANTABLE_CAPABILITIES,
			{"whatsapp.templates.manage", "whatsapp.broadcasts.manage", "whatsapp.flows.manage", "whatsapp.commerce.manage"},
		)


if __name__ == "__main__":
	unittest.main()
