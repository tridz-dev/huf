# Copyright (c) 2025, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase


# AI Provider -> AI Pricing Discount (child, links AI Model) -> AI Model -> AI Provider is a cycle for the record generator,
# and a provider does not need an AI Model to exist.
IGNORE_TEST_RECORD_DEPENDENCIES = ["AI Model"]


class TestAIProvider(IntegrationTestCase):
	def _provider(self, **kw):
		return frappe.get_doc(
			{"doctype": "AI Provider", "provider_name": "ExtraHdrTest", "provider_brand": "other", "api_key": "k", **kw}
		)

	def test_extra_headers_accepts_json_object(self):
		doc = self._provider(extra_headers='{"x-opencode-session": "huf"}')
		doc.validate_extra_headers()

	def test_extra_headers_blank_is_fine(self):
		self._provider(extra_headers="").validate_extra_headers()

	def test_extra_headers_rejects_bad_json_and_non_objects(self):
		for bad in ("not json", "[1, 2]", '{"a": {"b": 1}}'):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				self._provider(extra_headers=bad).validate_extra_headers()

	def test_extra_headers_rejects_credentials(self):
		with self.assertRaises(frappe.ValidationError):
			self._provider(extra_headers='{"Authorization": "Bearer x"}').validate_extra_headers()

	def test_spaced_name_rejected_except_for_huf_inference(self):
		doc = self._provider(provider_name="Two Words")
		setattr(doc, "__islocal", 1)
		with self.assertRaises(frappe.ValidationError):
			doc.validate_provider_name()
		hufi = self._provider(provider_name="HUF Inference", provider_brand="huf-inference", api_key="")
		setattr(hufi, "__islocal", 1)
		hufi.validate_provider_name()
		hufi.validate_api_key()
