from unittest.mock import AsyncMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.automation import api, attachments, hooks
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
			disabled=1, file_attachments=[dict(CHILD, parent="forged", name="forged"), TOP],
		)

		def read():
			return next(row for row in api.list_triggers(automation.name) if row["name"] == trigger["name"])["file_attachments"]

		self.assertEqual(read(), [CHILD, TOP])
		child = frappe.get_doc("Automation Trigger", trigger["name"]).file_attachments[0]
		self.assertNotEqual(child.name, "forged")
		self.assertEqual(child.parent, trigger["name"])
		api.update_trigger(trigger["name"], disabled=1)
		api.update_trigger(trigger["name"], file_attachments=None)
		self.assertEqual(read(), [CHILD, TOP])
		with self.assertRaises(frappe.ValidationError):
			api.update_trigger(trigger["name"], reference_doctype="User")
		self.assertEqual(read(), [CHILD, TOP])
		api.update_trigger(trigger["name"], file_attachments=[TOP])
		self.assertEqual(read(), [TOP])
		api.update_trigger(trigger["name"], reference_doctype="Web Form")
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

		def matching_files(doctype, *, filters, pluck, order_by):
			self.assertEqual(doctype, "File")
			self.assertEqual(pluck, "name")
			return {
				"/files/audit-first.png": ["fixture-first-private", "fixture-first"],
				"/private/files/audit-second.png": ["fixture-second"],
			}.get(filters["file_url"], [])

		def permitted(doctype, action, *, doc, user):
			self.assertEqual(user, "Administrator")
			self.assertEqual(action, "read")
			return doctype == "Web Page" or doc in {"fixture-first", "fixture-second"}

		def resolve():
			return attachments.readable_event_files([TOP, CHILD], doc, "Administrator")

		with (
			patch.object(frappe.db, "get_value", return_value=1),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe, "get_all", side_effect=matching_files) as get_files,
			patch.object(frappe, "has_permission", side_effect=permitted) as access,
		):
			self.assertEqual(resolve(), [
				("fixture-first", "/files/audit-first.png"),
				("fixture-second", "/private/files/audit-second.png"),
			])
			get_files.reset_mock()
			self.assertEqual(attachments.readable_event_files([TOP, CHILD], doc, None), [])
			access.side_effect = None
			access.return_value = False
			self.assertEqual(resolve(), [])
			get_files.assert_not_called()

	def test_rejects_fields_not_readable_by_actor(self):
		page_meta = frappe.get_meta("Web Page")
		child_meta = frappe.get_meta("Web Page Block")
		doc = {"doctype": "Web Page", "name": "Fixture", "meta_image": "/files/first.png",
			"page_blocks": [{"background_image": "/files/second.png"}]}
		with (
			patch.object(frappe.db, "get_value", return_value=1),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(frappe, "get_meta", side_effect={"Web Page": page_meta, "Web Page Block": child_meta}.__getitem__),
			patch.object(page_meta, "get_permitted_fieldnames", return_value=["page_blocks"]),
			patch.object(child_meta, "get_permitted_fieldnames", return_value=[]),
			patch.object(frappe, "get_all") as get_files,
		):
			self.assertEqual(attachments.readable_event_files([TOP, CHILD], doc, "Administrator"), [])
			get_files.assert_not_called()

	def test_worker_passes_approved_ids_to_processors(self):
		ocr = AsyncMock(return_value={"success": True, "text": "Synthetic OCR"})
		with (
			patch.object(frappe.db, "get_value", return_value="fixture-agent"),
			patch.object(hooks, "readable_event_files", return_value=[
				("approved-document", "/files/audit.pdf"),
				("approved-audio", "/files/audit.wav"),
			]) as files,
			patch("huf.ai.sdk_tools.handle_ocr_document", ocr),
			patch("huf.ai.audio_service.transcribe_audio_file", return_value={"success": True}) as stt,
			patch("huf.ai.automation.runner.run_automation"),
		):
			doc = {"doctype": "Web Page", "name": "Fixture"}
			hooks.run_automation_for_doc(
				{"automation": "Fixture automation", "file_attachments": [TOP]}, doc, "on_update", "Administrator",
			)
		files.assert_called_once_with([TOP], doc, "Administrator")
		ocr.assert_awaited_once_with(file_id="approved-document", agent_name="fixture-agent")
		stt.assert_called_once_with(file_id="approved-audio", agent_name="fixture-agent")


class TestListTriggersWebhookFields(IntegrationTestCase):
	def test_list_triggers_returns_webhook_settings_but_not_secrets(self):
		frappe.set_user("Administrator")
		automation = make_automation()
		trigger = api.create_trigger(
			automation.name, "Webhook", disabled=1, auth_mode="Bearer Token",
			response_mode="Async", allowed_methods="PUT",
			webhook_slug="test-slug-" + frappe.generate_hash(length=8).lower(),
			signature_header="X-Test-Signature",
		)
		row = next(r for r in api.list_triggers(automation.name) if r["name"] == trigger["name"])
		self.assertEqual(row["webhook_slug"], trigger["webhook_slug"])
		self.assertTrue(row["webhook_slug"].startswith("test-slug-"))
		self.assertEqual(row["signature_header"], "X-Test-Signature")
		self.assertEqual(row["auth_mode"], "Bearer Token")
		self.assertEqual(row["response_mode"], "Async")
		self.assertEqual(row["allowed_methods"], "PUT")
		self.assertNotIn("webhook_key", row)
		self.assertNotIn("secret", row)
