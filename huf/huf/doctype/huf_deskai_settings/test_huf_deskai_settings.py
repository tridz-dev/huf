import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from frappe.tests import IntegrationTestCase

from huf.patches.v1 import migrate_deskai_settings


class TestHufDeskAISettingsMigration(IntegrationTestCase):
	def test_absent_legacy_app_leaves_snapshot_pending_without_enabling(self):
		settings = _Settings()
		with (
			patch.object(migrate_deskai_settings.frappe.db, "exists", side_effect=[True, False]),
			patch.object(migrate_deskai_settings.frappe, "get_single", return_value=settings),
		):
			migrate_deskai_settings.execute()

		self.assertEqual(settings.enabled, 0)
		self.assertEqual(settings.cutover_status, "Not Required")
		self.assertIsNone(settings.legacy_snapshot)
		self.assertEqual(settings.legacy_snapshot_taken, 0)
		settings.save.assert_not_called()

	def test_legacy_app_without_singleton_stays_pending_and_cutover_gated(self):
		settings = _Settings()
		with (
			patch.object(migrate_deskai_settings.frappe.db, "exists", side_effect=[True, True]),
			patch.object(migrate_deskai_settings.frappe, "get_single", return_value=settings),
			patch.object(migrate_deskai_settings.frappe.db, "sql", return_value=[]),
		):
			migrate_deskai_settings.execute()

		self.assertEqual(settings.cutover_status, "Cutover Required")
		self.assertEqual(settings.legacy_snapshot_taken, 0)
		settings.save.assert_called_once_with(ignore_permissions=True)

	def test_explicit_disabled_and_legacy_data_are_preserved(self):
		settings = _Settings()
		legacy_values = [
			SimpleNamespace(field="enabled", value="0"),
			SimpleNamespace(field="toggle_position", value="Top Right"),
			SimpleNamespace(field="default_agent", value="Desk Assistant"),
		]
		with (
			patch.object(migrate_deskai_settings.frappe.db, "exists", side_effect=[True, True]),
			patch.object(migrate_deskai_settings.frappe, "get_single", return_value=settings),
			patch.object(
				migrate_deskai_settings.frappe.db,
				"sql",
				side_effect=[[SimpleNamespace(field="enabled")], legacy_values],
			),
			patch.object(
				migrate_deskai_settings.frappe.db,
				"get_all",
				return_value=[SimpleNamespace(tool="db_delete")],
			),
		):
			migrate_deskai_settings.execute()

		snapshot = json.loads(settings.legacy_snapshot)
		self.assertEqual(snapshot["enabled"], "0")
		self.assertEqual(snapshot["enabled_tools"], ["db_delete"])
		self.assertEqual(settings.enabled, 0)
		self.assertEqual(settings.default_agent, "Desk Assistant")
		self.assertEqual(settings.launcher_position, "Top Right")
		self.assertEqual(json.loads(settings.allowed_actions), [])
		self.assertEqual(settings.cutover_status, "Cutover Required")

	def test_repeated_migration_does_not_overwrite_huf_changes(self):
		settings = _Settings()
		settings.legacy_snapshot_taken = 1
		settings.enabled = 1
		with (
			patch.object(migrate_deskai_settings.frappe, "get_single", return_value=settings),
			patch.object(migrate_deskai_settings.frappe.db, "exists") as exists,
		):
			migrate_deskai_settings.execute()

		exists.assert_called_once_with("DocType", "Huf DeskAI Settings")
		self.assertEqual(settings.enabled, 1)
		settings.save.assert_not_called()


class _Settings:
	def __init__(self):
		self.enabled = 0
		self.default_agent = None
		self.allowed_actions = "[]"
		self.launcher_position = "Bottom Right"
		self.launcher_style = "Icon Only"
		self.voice_enabled = 0
		self.policy_generation = 0
		self.cutover_status = "Not Required"
		self.legacy_snapshot = None
		self.legacy_snapshot_taken = 0
		self.save = Mock()
