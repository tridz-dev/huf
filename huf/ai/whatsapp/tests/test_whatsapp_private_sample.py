# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A /private/files header sample needs File read permission and a WhatsApp media attachment doctype."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.gateway_adapters import whatsapp_bridge as wb

URL = "/private/files/a.png"


def _check(file_name="F1", attached="WhatsApp Templates", can_read=True):
	f = MagicMock(attached_to_doctype=attached)
	with patch.object(wb.frappe.db, "get_value", return_value=file_name), \
			patch.object(wb.frappe, "get_doc", return_value=f), \
			patch.object(wb.frappe, "has_permission", return_value=can_read) as perm:
		return wb._check_sample_reference(URL), perm


class TestPrivateSample(unittest.TestCase):
	def test_readable_media_file_is_accepted(self):
		problem, perm = _check()
		self.assertIsNone(problem)
		perm.assert_called_once()

	def test_unreadable_file_is_refused(self):
		self.assertEqual(_check(can_read=False)[0]["code"], "sample_not_permitted")

	def test_other_doctype_attachment_is_refused(self):
		self.assertEqual(_check(attached="User")[0]["code"], "sample_not_permitted")
		self.assertEqual(_check(attached=None)[0]["code"], "sample_not_permitted")

	def test_unknown_file_is_not_found(self):
		self.assertEqual(_check(file_name=None)[0]["code"], "sample_not_found")


if __name__ == "__main__":
	unittest.main()
