"""The AI kill switch must work without a web restart (the cached site config is stale until one)."""

import unittest
from unittest.mock import patch

import frappe

from huf.ai.run_budget import _site_switch_off


class TestSwitchReadsTheSiteConfigFile(unittest.TestCase):
	def test_switch_set_in_the_file_after_the_cache_was_loaded_is_honoured(self):
		with (
			patch.dict(frappe.local.conf, {"huf_ai_disabled": 0}),
			patch.object(frappe, "get_site_config", return_value=frappe._dict(huf_ai_disabled=1)),
		):
			self.assertTrue(_site_switch_off())

	def test_off_in_both_means_on(self):
		with (
			patch.dict(frappe.local.conf, {"huf_ai_disabled": 0}),
			patch.object(frappe, "get_site_config", return_value=frappe._dict()),
		):
			self.assertFalse(_site_switch_off())

	def test_unreadable_file_keeps_the_cached_value(self):
		with (
			patch.dict(frappe.local.conf, {"huf_ai_disabled": 1}),
			patch.object(frappe, "get_site_config", side_effect=OSError),
		):
			self.assertTrue(_site_switch_off())
		with (
			patch.dict(frappe.local.conf, {"huf_ai_disabled": 0}),
			patch.object(frappe, "get_site_config", side_effect=OSError),
		):
			self.assertFalse(_site_switch_off())
