"""Tests for the per-app discovery scan cache fallback behavior."""

import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.tools import registry
from huf.ai.tools.support import scan_cache


class TestScanCacheShape(unittest.TestCase):
	def _scan_apps_with_cache_value(self, cache_value):
		settings = SimpleNamespace(last_app_scans=cache_value)
		database = SimpleNamespace(exists=lambda *args, **kwargs: True)
		with (
			patch.object(scan_cache.frappe, "db", database),
			patch.object(scan_cache.frappe, "get_single", return_value=settings),
			patch.object(scan_cache.frappe, "get_installed_apps", return_value=["synthetic_app"]),
			patch.object(
				scan_cache,
				"_get_app_modified_time",
				return_value=datetime(2026, 12, 2, 12, 0, 0),
			),
		):
			return scan_cache._get_cached_scans(), scan_cache._get_apps_to_scan()

	def test_missing_invalid_and_non_object_cache_values_rescan(self):
		for value in (None, "{bad json", "[]", '"cached"', "null"):
			with self.subTest(value=value):
				cached_scans, apps_to_scan = self._scan_apps_with_cache_value(value)
				self.assertEqual(cached_scans, {})
				self.assertEqual(apps_to_scan, ["synthetic_app"])

	def test_valid_object_cache_keeps_timestamp_comparison(self):
		cached_scans, apps_to_scan = self._scan_apps_with_cache_value(
			'{"synthetic_app":"2000-01-01T00:00:00"}'
		)
		self.assertEqual(cached_scans, {"synthetic_app": "2000-01-01T00:00:00"})
		self.assertEqual(apps_to_scan, ["synthetic_app"])

	def test_get_tools_by_app_rescans_and_rewrites_non_object_cache(self):
		settings = SimpleNamespace(last_app_scans="[]", save=lambda **kwargs: None)
		database = SimpleNamespace(exists=lambda *args, **kwargs: True)
		with (
			patch.object(scan_cache.frappe, "db", database),
			patch.object(scan_cache.frappe, "get_single", return_value=settings),
			patch.object(scan_cache.frappe, "get_installed_apps", return_value=["synthetic_app"]),
			patch.object(
				scan_cache,
				"_get_app_modified_time",
				return_value=datetime(2026, 12, 2, 12, 0, 0),
			),
			patch.object(
				scan_cache,
				"now_datetime",
				return_value=datetime(2026, 12, 2, 12, 1, 0),
			),
			patch.object(
				registry.frappe,
				"get_hooks",
				return_value=[{"tool_name": "synthetic_tool", "function_path": "synthetic.run"}],
			),
		):
			tools = registry.get_tools_by_app(apps_to_scan=None, use_cache=True)

		self.assertEqual(tools["synthetic_app"][0]["tool_name"], "synthetic_tool")
		self.assertEqual(
			json.loads(settings.last_app_scans),
			{"synthetic_app": "2026-12-02T12:01:00"},
		)
