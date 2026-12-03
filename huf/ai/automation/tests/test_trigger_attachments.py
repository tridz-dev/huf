from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.automation import api, attachments
from huf.testing.factories import make_automation

TOP = {"source_type": "DocField", "field_name": "meta_image", "child_table": None}
CHILD = {"source_type": "Child Table Field", "field_name": "background_image", "child_table": "page_blocks"}


class TestTriggerAttachments(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def test_create_reload_preserve_replace_and_clear(self):
		automation = make_automation()
		trigger = api.create_trigger(
			automation.name, "Doc Event", reference_doctype="Web Page", doc_event="on_update",
			disabled=1, file_attachments=[CHILD, TOP],
		)

		def read():
			return next(row for row in api.list_triggers(automation.name) if row["name"] == trigger["name"])["file_attachments"]

		self.assertEqual(read(), [CHILD, TOP])
		api.update_trigger(trigger["name"], disabled=1)
		api.update_trigger(trigger["name"], file_attachments=None)
		self.assertEqual(read(), [CHILD, TOP])
		with self.assertRaises(frappe.ValidationError):
			api.update_trigger(trigger["name"], reference_doctype="User")
		self.assertEqual(read(), [CHILD, TOP])
		api.update_trigger(trigger["name"], file_attachments=[TOP])
		self.assertEqual(read(), [TOP])
		api.update_trigger(trigger["name"], file_attachments=[])
		self.assertEqual(read(), [])

	def test_validation_supports_only_attachment_selectors(self):
		with self.assertRaises(frappe.ValidationError):
			attachments.normalize_selectors("Doc Event", "Web Page", [
				{"source_type": "DocField", "field_name": "title"},
			])
		with self.assertRaises(frappe.ValidationError):
			attachments.normalize_selectors("Schedule", "Web Page", [TOP])
		with self.assertRaises(frappe.ValidationError):
			attachments.normalize_selectors("Doc Event", "Web Page", [
				{**CHILD, "child_table": "title"},
			])

	def test_resolves_only_registered_readable_files(self):
		doc = {
			"doctype": "Web Page", "name": "Synthetic page",
			"meta_image": "/files/audit-first.png",
			"page_blocks": [
				{"background_image": "/private/files/audit-second.png"},
				{"background_image": "/files/audit-unregistered.png"},
			],
		}

		def value(doctype, key, field):
			if doctype == "User":
				return 1
			self.assertEqual(doctype, "File")
			return {
				"/files/audit-first.png": "fixture-first",
				"/private/files/audit-second.png": "fixture-second",
			}.get(key["file_url"])

		def permitted(doctype, action, *, doc, user):
			self.assertEqual(user, "Administrator")
			self.assertEqual(action, "read")
			return doctype == "Web Page" or doc == "fixture-first"

		with (
			patch.object(frappe.db, "get_value", side_effect=value),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe, "has_permission", side_effect=permitted),
		):
			self.assertEqual(attachments.readable_event_files([TOP, CHILD], doc, "Administrator"), [
				("fixture-first", "/files/audit-first.png"),
			])
			self.assertEqual(attachments.readable_event_files([TOP, CHILD], doc, None), [])
