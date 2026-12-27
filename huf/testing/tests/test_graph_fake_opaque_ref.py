# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The fake Graph API accepts ``biz_opaque_callback_data`` on any message type, as Meta does (a flow step's node id; Q-2)."""

import unittest

import requests

from huf.testing import fake_graph_server as fake

SENDER = "15550001111"


class TestFakeGraphOpaqueRef(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.server = fake.FakeGraphServer().start()

	@classmethod
	def tearDownClass(cls):
		cls.server.stop()

	def _send(self, **extra):
		body = {"messaging_product": "whatsapp", "to": SENDER, "type": "text", "text": {"body": "hi"}, **extra}
		return requests.post(
			f"{self.server.url}/{self.server.version}/{self.server.phone_id}/messages", json=body,
			headers={"Authorization": f"Bearer {self.server.token}"}, timeout=5,
		)

	def test_a_step_reference_is_accepted(self):
		self.assertEqual(self._send(biz_opaque_callback_data="menu_send").status_code, 200)
		self.assertEqual(self._send(biz_opaque_callback_data="x" * 256).status_code, 200)

	def test_an_empty_too_long_or_non_string_reference_is_refused(self):
		for bad in ("", "x" * 257, 5):
			self.assertEqual(self._send(biz_opaque_callback_data=bad).status_code, 400, bad)

	def test_other_unknown_fields_are_still_refused(self):
		self.assertEqual(self._send(extra="field").status_code, 400)
