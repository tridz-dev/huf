# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A /private/files header sample needs File read permission and a WhatsApp media attachment doctype."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.gateway_adapters import whatsapp_bridge as wb

URL = "/private/files/a.png"


def _check(file_name="F1", attached="WhatsApp Templates", can_read=True, can_write=True, docs=None):
	docs = docs or {file_name: MagicMock(attached_to_doctype=attached, attached_to_name="T1")}
	names = [] if file_name is None else list(docs)

	def perm(doctype, ptype, doc=None):
		return can_read if ptype == "read" else can_write

	with patch.object(wb.frappe, "get_all", return_value=names), \
			patch.object(wb.frappe, "get_doc", side_effect=lambda dt, n: docs[n]), \
			patch.object(wb.frappe, "has_permission", side_effect=perm) as p:
		return wb._check_sample_reference(URL), p


class TestPrivateSample(unittest.TestCase):
	def test_readable_media_file_is_accepted(self):
		problem, perm = _check()
		self.assertIsNone(problem)
		self.assertEqual(perm.call_count, 2)

	def test_parent_without_write_is_refused(self):
		self.assertEqual(_check(can_write=False)[0]["code"], "sample_not_permitted")

	def test_inbound_message_media_is_refused(self):
		self.assertEqual(_check(attached="WhatsApp Message")[0]["code"], "sample_not_permitted")

	def test_duplicate_url_checks_every_row(self):
		docs = {"F1": MagicMock(attached_to_doctype="User", attached_to_name="u"),
			"F2": MagicMock(attached_to_doctype="WhatsApp Templates", attached_to_name="T1")}
		self.assertIsNone(_check(docs=docs)[0])

	def test_unreadable_file_is_refused(self):
		self.assertEqual(_check(can_read=False)[0]["code"], "sample_not_permitted")

	def test_other_doctype_attachment_is_refused(self):
		self.assertEqual(_check(attached="User")[0]["code"], "sample_not_permitted")
		self.assertEqual(_check(attached=None)[0]["code"], "sample_not_permitted")

	def test_unknown_file_is_not_found(self):
		self.assertEqual(_check(file_name=None)[0]["code"], "sample_not_found")


if __name__ == "__main__":
	unittest.main()
