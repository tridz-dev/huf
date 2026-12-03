"""Offline contract tests for partial failures during a full tool-registry sync."""

import logging
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.tools import registry as tool_registry


class _Store:
	def __init__(self, apps, hooks, rows):
		self.apps = list(apps)
		self.hooks = hooks
		self.rows = {row["tool_name"]: {"name": row["tool_name"], **row} for row in rows}
		self.deleted = []
		self.created = []
		self.updated = []
		self.session = SimpleNamespace(user="Administrator")
		self.db = SimpleNamespace(exists=lambda *args, **kwargs: False)
		self.DoesNotExistError = type("DoesNotExistError", (Exception,), {})
		self.ValidationError = type("ValidationError", (Exception,), {})

	def only_for(self, role):
		assert role == "System Manager"

	def get_installed_apps(self):
		return list(self.apps)

	def get_hooks(self, hook_name, app_name=None):
		assert hook_name == "huf_tools"
		return self.hooks.get(app_name, [])

	def get_all(self, doctype, filters=None, fields=None, **kwargs):
		if doctype != "Agent Tool Function":
			return []
		rows = list(self.rows.values())
		if filters and "tool_name" in filters:
			wanted = set(filters["tool_name"][1])
			rows = [row for row in rows if row["tool_name"] in wanted]
		if filters and "types" in filters:
			rows = [row for row in rows if row.get("types") == filters["types"]]
		return [SimpleNamespace(**row) for row in rows]

	def get_doc(self, *args):
		if len(args) == 1 and isinstance(args[0], dict):
			payload = dict(args[0])
			store = self

			class NewDoc:
				def insert(self, **kwargs):
					payload.setdefault("name", payload["tool_name"])
					payload.setdefault("name", payload["tool_name"])
					store.rows[payload["tool_name"]] = payload
					store.created.append(payload["tool_name"])

			return NewDoc()

		_, name = args
		row = next(row for row in self.rows.values() if row["name"] == name)
		store = self

		class ExistingDoc:
			def update(self, values):
				row.update(values)

			def save(self, **kwargs):
				store.updated.append(row["tool_name"])

		return ExistingDoc()

	def delete_doc(self, doctype, name, **kwargs):
		row = next(row for row in self.rows.values() if row["name"] == name)
		self.deleted.append(row["tool_name"])
		del self.rows[row["tool_name"]]

	def log_error(self, **kwargs):
		pass


def _tool(name="retained_tool", path="addon.api.run", app="addon"):
	return {
		"tool_name": name,
		"function_path": path,
		"description": "Synthetic fixture tool",
		"parameters": [],
		"provider_app": app,
		"types": "App Provided",
	}


def _run_sync(apps, hooks, rows, import_errors=(), apps_to_scan=None):
	store = _Store(apps, hooks, rows)
	import_errors = set(import_errors)

	def import_module(module_name):
		if module_name in import_errors:
			raise ModuleNotFoundError("synthetic fixture import error")
		return SimpleNamespace(run=lambda: "ok")

	with (
		patch.object(tool_registry, "frappe", store),
		patch("huf.ai.tools.support.registry_cleanup.frappe", store),
		patch.object(tool_registry, "logger", logging.getLogger("tool-registry-sync-fixture")),
		patch.object(tool_registry, "importlib", SimpleNamespace(import_module=import_module)),
		patch.object(tool_registry, "commit_if_background"),
	):
		result = tool_registry.sync_discovered_tools(
			apps_to_scan=apps_to_scan,
			use_cache=False,
		)
	return store, result


class TestPartialToolRegistrySync(unittest.TestCase):
	def test_same_app_and_path_survive_import_failure_and_recover(self):
		retained = _tool()
		retained["description"] = "Stable description"
		retained["sentinel_metadata"] = "preserved across sync"
		other_app_tool = _tool("other_tool", "other.api.run", "other")
		store, result = _run_sync(
			["addon", "other"],
			{"addon": [retained], "other": [other_app_tool]},
			[retained, other_app_tool],
			import_errors={"addon.api"},
		)
		self.assertGreater(result["error_count"], 0)
		self.assertEqual(store.deleted, [])
		self.assertIn("retained_tool", store.rows)
		self.assertIn("other_tool", store.rows)
		self.assertEqual(store.rows["retained_tool"], {"name": "retained_tool", **retained})

		store, recovered = _run_sync(
			["addon"],
			{"addon": [retained]},
			[store.rows["retained_tool"]],
		)
		self.assertEqual(recovered["error_count"], 0, recovered["errors"])
		self.assertEqual(store.created, [])
		self.assertEqual(store.updated, ["retained_tool"])
		self.assertEqual(store.rows["retained_tool"]["function_path"], "addon.api.run")
		self.assertEqual(store.rows["retained_tool"]["description"], "Stable description")
		self.assertEqual(store.rows["retained_tool"]["sentinel_metadata"], "preserved across sync")

	def test_same_name_with_different_prior_path_is_not_preserved(self):
		previous = _tool(path="addon.old.run")
		declared = _tool(path="addon.new.run")
		store, result = _run_sync(
			["addon"],
			{"addon": [declared]},
			[previous],
			import_errors={"addon.new"},
		)
		self.assertGreater(result["error_count"], 0)
		self.assertEqual(store.deleted, ["retained_tool"])
		self.assertNotIn("retained_tool", store.rows)

	def test_same_name_and_path_from_another_app_is_not_preserved(self):
		previous = _tool(app="other")
		declared = _tool(app="addon")
		store, result = _run_sync(
			["addon"],
			{"addon": [declared]},
			[previous],
			import_errors={"addon.api"},
		)
		self.assertGreater(result["error_count"], 0)
		self.assertEqual(store.deleted, ["retained_tool"])
		self.assertNotIn("retained_tool", store.rows)

	def test_removed_or_renamed_declaration_is_pruned(self):
		previous = _tool()
		rename = _tool(name="renamed_tool", path="addon.api.run")
		store, result = _run_sync(
			["addon"],
			{"addon": [rename]},
			[previous],
		)
		self.assertEqual(result["error_count"], 0, result["errors"])
		self.assertEqual(store.deleted, ["retained_tool"])
		self.assertEqual(store.created, ["renamed_tool"])
		self.assertEqual(set(store.rows), {"renamed_tool"})

	def test_valid_same_name_from_second_app_updates_global_unique_row(self):
		previous = _tool()
		app_a = _tool(path="addon.api.run", app="addon")
		app_b = _tool(path="second.api.run", app="second")
		store, result = _run_sync(
			["addon", "second"],
			{"addon": [app_a], "second": [app_b]},
			[previous],
			import_errors={"addon.api"},
		)
		self.assertGreater(result["error_count"], 0)
		self.assertEqual(store.created, [])
		self.assertEqual(store.updated, ["retained_tool"])
		self.assertEqual(store.rows["retained_tool"]["provider_app"], "second")
		self.assertEqual(store.rows["retained_tool"]["function_path"], "second.api.run")

	def test_incremental_failure_keeps_existing_row(self):
		previous = _tool()
		store, result = _run_sync(
			["addon"],
			{"addon": [previous]},
			[previous],
			import_errors={"addon.api"},
			apps_to_scan=["addon"],
		)
		self.assertGreater(result["error_count"], 0)
		self.assertEqual(store.deleted, [])
		self.assertIn("retained_tool", store.rows)
