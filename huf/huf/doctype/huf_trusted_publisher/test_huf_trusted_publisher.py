# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# See license.txt

import base64

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.plugins.signing import generate_keypair
from huf.huf.doctype.huf_trusted_publisher.huf_trusted_publisher import get_trusted_public_key


class TestHufTrustedPublisher(IntegrationTestCase):
	def _pub(self):
		return generate_keypair()[1]

	def _make(self, publisher_id="com.example.test", **overrides):
		doc = {
			"doctype": "Huf Trusted Publisher",
			"publisher_id": publisher_id,
			"display_name": "Example",
			"public_key": self._pub(),
		}
		doc.update(overrides)
		return frappe.get_doc(doc).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()

	def test_active_publisher_key_is_returned(self):
		doc = self._make()
		self.assertEqual(get_trusted_public_key(doc.name), doc.public_key)

	def test_revoked_publisher_key_is_not_trusted(self):
		doc = self._make(publisher_id="com.example.revoked")
		doc.status = "Revoked"
		doc.save(ignore_permissions=True)
		self.assertIsNone(get_trusted_public_key(doc.name))

	def test_unknown_publisher_has_no_key(self):
		self.assertIsNone(get_trusted_public_key("com.nobody.here"))
		self.assertIsNone(get_trusted_public_key(""))
		self.assertIsNone(get_trusted_public_key(None))

	def test_rejects_malformed_key(self):
		with self.assertRaises(frappe.ValidationError):
			self._make(publisher_id="com.example.badkey", public_key="not-a-key")

	def test_rejects_wrong_length_key(self):
		short = base64.b64encode(b"x" * 31).decode()
		with self.assertRaises(frappe.ValidationError):
			self._make(publisher_id="com.example.short", public_key=short)

	def test_rejects_invalid_publisher_id(self):
		for bad in ("Com.Acme", "acme..x", "1acme", "has space", "../x"):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				self._make(publisher_id=bad)

	def test_public_key_whitespace_is_stripped(self):
		doc = self._make(publisher_id="com.example.ws", public_key=f"  {self._pub()}\n")
		self.assertEqual(doc.public_key, doc.public_key.strip())

	def test_duplicate_publisher_rejected(self):
		self._make(publisher_id="com.example.dup")
		with self.assertRaises(frappe.DuplicateEntryError):
			self._make(publisher_id="com.example.dup")

	def test_private_key_field_absent(self):
		meta = frappe.get_meta("Huf Trusted Publisher")
		self.assertFalse(any("private" in f.fieldname for f in meta.fields))

	def test_system_manager_only_writes(self):
		meta = frappe.get_meta("Huf Trusted Publisher")
		writers = {p.role for p in meta.permissions if p.write or p.create}
		self.assertEqual(writers, {"System Manager"})
