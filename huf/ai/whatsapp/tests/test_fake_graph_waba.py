# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The fake Graph API answers what credential verification asks of a business account."""

from __future__ import annotations

import unittest

import requests

from huf.testing.fake_graph_server import FakeGraphServer


class TestFakeGraphWaba(unittest.TestCase):
	def test_phone_numbers_of_the_business_account(self):
		with FakeGraphServer() as server:
			headers = {"Authorization": f"Bearer {server.token}"}
			got = requests.get(f"{server.url}/{server.version}/{server.waba_id}/phone_numbers", params={"fields": "id"}, headers=headers, timeout=5)
			self.assertEqual(got.json()["data"], [{"id": server.phone_id}])
			server.assert_clean()
