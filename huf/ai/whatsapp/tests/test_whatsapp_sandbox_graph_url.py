# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""``graph_api_url`` outside tests is honoured only for hosts in site-config ``whatsapp_sandbox_graph_hosts``."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.gateway_adapters.whatsapp_parts import sandbox_graph

KEY = "whatsapp_sandbox_graph_hosts"
EMULATOR = "http://emulator.internal:8080"


class TestSandboxGraphUrl(unittest.TestCase):
	def setUp(self):
		conf = patch.dict(frappe.conf)
		conf.start()
		self.addCleanup(conf.stop)
		frappe.conf.pop(KEY, None)
		files = patch.object(sandbox_graph, "site_file_hosts", return_value=set())  # the site's own file is not under test here
		files.start()
		self.addCleanup(files.stop)
		self._in_test = getattr(frappe.flags, "in_test", False)
		frappe.flags.in_test = False  # production behaviour
		self.addCleanup(setattr, frappe.flags, "in_test", self._in_test)

	def test_default_ignores_override(self):
		self.assertEqual(bridge.graph_base_url(EMULATOR), bridge.GRAPH_HOST)
		self.assertEqual(bridge.graph_base_url(None), bridge.GRAPH_HOST)
		self.assertEqual(sandbox_graph.sandbox_graph_hosts(), set())

	def test_listed_host_is_honoured(self):
		frappe.conf[KEY] = ["emulator.internal:8080"]
		self.assertEqual(bridge.graph_base_url(EMULATOR + "/"), EMULATOR)

	def test_comma_string_and_case(self):
		frappe.conf[KEY] = "other.internal, Emulator.Internal:8080"
		self.assertEqual(bridge.graph_base_url("http://EMULATOR.internal:8080"), "http://EMULATOR.internal:8080")

	def test_unlisted_host_or_port_is_ignored(self):
		frappe.conf[KEY] = ["emulator.internal:8080"]
		for url in ("http://evil.example", "http://emulator.internal:9999", "http://emulator.internal", "https://graph.example.test"):
			self.assertEqual(bridge.graph_base_url(url), bridge.GRAPH_HOST, url)

	def test_bad_scheme_and_embedded_credentials_are_ignored(self):
		frappe.conf[KEY] = ["emulator.internal:8080"]
		for url in ("ftp://emulator.internal:8080", "http://user:pw@emulator.internal:8080", "//emulator.internal:8080"):
			self.assertEqual(bridge.graph_base_url(url), bridge.GRAPH_HOST, url)

	def test_empty_config_allows_nothing(self):
		frappe.conf[KEY] = ""
		self.assertEqual(bridge.graph_base_url(EMULATOR), bridge.GRAPH_HOST)

	def test_media_host_check_follows_the_list(self):
		url = EMULATOR + "/media/MID-1"
		self.assertFalse(bridge._is_media_host(url))
		frappe.conf[KEY] = ["emulator.internal:8080"]
		self.assertTrue(bridge._is_media_host(url))
		self.assertFalse(bridge._is_media_host("http://evil.example/media/x"))

	def test_in_test_behaviour_unchanged(self):
		frappe.flags.in_test = True
		self.assertEqual(bridge.graph_base_url(EMULATOR), EMULATOR)
