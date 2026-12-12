# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Flow Version history on a real bench: snapshot on publish, immutability, rollback, permissions.

Run with:
    bench --site <site> run-tests --app huf --module huf.ai.flow.tests.test_flow_version_history
"""

import copy
import json
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow import api as flow_api
from huf.ai.flow.tests.test_flow_publish import _graph
from huf.ai.flow.versions import api as versions_api
from huf.ai.flow.versions import service
from huf.testing.factories import make_user


def _with_value(graph, value):
	g = copy.deepcopy(graph)
	g["nodes"][1]["config"]["value"] = value
	return g


class TestFlowVersionHistory(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.flow_id = f"_test-fv-{frappe.generate_hash(length=8)}"
		self.base = _graph()
		frappe.get_doc(
			{
				"doctype": "Flow Definition", "flow_id": self.flow_id, "flow_name": "Version test",
				"status": "Draft", "definition_json": json.dumps(self.base),
			}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		if frappe.db.exists("Flow Definition", self.flow_id):
			frappe.delete_doc("Flow Definition", self.flow_id, ignore_permissions=True, force=True)
		frappe.db.commit()

	def _save(self, graph):
		frappe.db.set_value("Flow Definition", self.flow_id, "definition_json", json.dumps(graph))

	def _publish_three(self):
		for value in ("one", "two", "three"):
			self._save(_with_value(self.base, value))
			flow_api.publish_flow(self.flow_id, note=f"note {value}")

	def test_three_publishes_make_three_versions(self):
		self._publish_three()
		rows = versions_api.list_flow_versions(self.flow_id)
		self.assertEqual([r["version_number"] for r in rows], [3, 2, 1])
		self.assertEqual(rows[2]["note"], "note one")
		self.assertEqual(rows[0]["published_by"], "Administrator")

	def test_republish_of_unchanged_flow_is_deduped(self):
		flow_api.publish_flow(self.flow_id)
		second = flow_api.publish_flow(self.flow_id)
		self.assertTrue(second["version_deduped"])
		self.assertEqual(len(versions_api.list_flow_versions(self.flow_id)), 1)

	def test_snapshot_never_stores_the_webhook_secret(self):
		flow_api.publish_flow(self.flow_id)
		stored = versions_api.get_flow_version(self.flow_id, 1)["definition_json"]
		self.assertNotIn("secret", stored["nodes"][0]["config"])

	def test_versions_are_immutable(self):
		flow_api.publish_flow(self.flow_id)
		doc = frappe.get_doc("Flow Version", f"{self.flow_id}-v1")
		doc.note = "tampered"
		with self.assertRaises(frappe.PermissionError):
			doc.save(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			frappe.delete_doc("Flow Version", doc.name, ignore_permissions=True, force=True)
		with self.assertRaises(frappe.PermissionError):
			doc.db_set("note", "x")
		manager = make_user(f"fv-mgr-{frappe.generate_hash(length=6)}@example.com", roles=["Huf Manager"])
		for ptype in ("write", "create", "delete"):
			self.assertFalse(frappe.has_permission("Flow Version", ptype, doc=doc, user=manager.name), ptype)
		self.assertTrue(frappe.has_permission("Flow Version", "read", doc=doc, user=manager.name))

	def test_rollback_creates_a_new_identical_version(self):
		self._publish_three()
		result = versions_api.rollback_flow_version(self.flow_id, 1)
		self.assertEqual(result["version_number"], 4)
		self.assertEqual(result["status"], "Active")
		v1 = frappe.db.get_value("Flow Version", f"{self.flow_id}-v1", ["definition_json", "fingerprint"], as_dict=True)
		v4 = frappe.db.get_value("Flow Version", f"{self.flow_id}-v4", ["definition_json", "fingerprint", "source", "rolled_back_from"], as_dict=True)
		self.assertEqual(v4.definition_json, v1.definition_json)
		self.assertEqual((v4.source, v4.rolled_back_from), ("rollback", 1))
		live = json.loads(frappe.db.get_value("Flow Definition", self.flow_id, "definition_json"))
		self.assertEqual(live["nodes"][1]["config"]["value"], "one")
		# history untouched
		self.assertEqual(frappe.db.get_value("Flow Version", f"{self.flow_id}-v3", "fingerprint") != v4.fingerprint, True)

	def test_rollback_keeps_webhook_secret_and_does_not_touch_runs(self):
		self._publish_three()
		run = frappe.get_doc(
			{"doctype": "Agent Flow Run", "flow_definition": self.flow_id, "status": "Waiting User", "pinned_fingerprint": "abc"}
		)
		run.insert(ignore_permissions=True)
		versions_api.rollback_flow_version(self.flow_id, 1)
		live = json.loads(frappe.db.get_value("Flow Definition", self.flow_id, "definition_json"))
		self.assertEqual(live["nodes"][0]["config"]["secret"], self.base["nodes"][0]["config"]["secret"])
		self.assertEqual(frappe.db.get_value("Agent Flow Run", run.name, "pinned_fingerprint"), "abc")

	def test_unknown_version_and_flow(self):
		with self.assertRaises(frappe.DoesNotExistError):
			versions_api.rollback_flow_version(self.flow_id, 9)
		with self.assertRaises(frappe.DoesNotExistError):
			versions_api.list_flow_versions("no-such-flow")

	def test_restore_to_draft_unpublishes_and_records_nothing(self):
		self._publish_three()
		result = versions_api.restore_flow_version_to_draft(self.flow_id, 2)
		self.assertEqual(result["status"], "Draft")
		self.assertEqual(frappe.db.get_value("Flow Definition", self.flow_id, "status"), "Draft")
		self.assertEqual(len(versions_api.list_flow_versions(self.flow_id)), 3)

	def test_diff_versions_and_current(self):
		self._publish_three()
		d = versions_api.diff_flow_versions(self.flow_id, 1, 3)
		self.assertEqual(d["changed"][0]["fields"], ["config.value"])
		self.assertTrue(versions_api.diff_flow_versions(self.flow_id, 3, "current")["identical"])

	def test_retention_prunes_oldest(self):
		with mock.patch.dict(frappe.conf, {service.RETENTION_CONF: 2}):
			self._publish_three()
		self.assertEqual([r["version_number"] for r in versions_api.list_flow_versions(self.flow_id)], [3, 2])
		# numbering continues after pruning
		self._save(_with_value(self.base, "four"))
		self.assertEqual(flow_api.publish_flow(self.flow_id)["version_number"], 4)

	def test_deleting_the_flow_deletes_its_history(self):
		flow_api.publish_flow(self.flow_id)
		frappe.delete_doc("Flow Definition", self.flow_id, ignore_permissions=True, force=True)
		self.assertFalse(frappe.db.exists("Flow Version", {"flow": self.flow_id}))

	def test_backfill_creates_v1_for_active_flows_once(self):
		frappe.db.set_value("Flow Definition", self.flow_id, "status", "Active")
		service.backfill_active_flows()
		service.backfill_active_flows()
		rows = versions_api.list_flow_versions(self.flow_id)
		self.assertEqual([(r["version_number"], r["source"]) for r in rows], [(1, "backfill")])

	# --- permissions -------------------------------------------------------------------------------------

	def test_rollback_of_code_snapshot_needs_execute_code(self):
		self._publish_three()
		code = _with_value(self.base, "code")
		code["nodes"].insert(1, {"id": "c", "type": "code.run", "config": {"code": "result = 1"}, "next": "o"})
		code["nodes"][0]["next"] = "c"
		frappe.get_doc(
			{
				"doctype": "Flow Version", "flow": self.flow_id, "version_number": 4, "source": "publish",
				"definition_json": json.dumps(code), "fingerprint": "f" * 64,
			}
		).insert(ignore_permissions=True)
		with mock.patch("huf.permissions.has_capability", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				versions_api.rollback_flow_version(self.flow_id, 4)
		self.assertEqual(len(versions_api.list_flow_versions(self.flow_id)), 4)

	def test_rollback_of_doc_trigger_snapshot_needs_publish_sensitive(self):
		doc_graph = _with_value(self.base, "doc")
		doc_graph["nodes"][0] = {"id": "t", "type": "trigger.doc-event", "config": {"doctype": "ToDo", "event": "on_trash"}, "next": "e"}
		self._save(doc_graph)
		flow_api.publish_flow(self.flow_id)
		self._save(self.base)
		flow_api.publish_flow(self.flow_id)
		with mock.patch("huf.ai.flow.publish_guard.can_publish_sensitive", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				versions_api.rollback_flow_version(self.flow_id, 1)
		self.assertEqual(len(versions_api.list_flow_versions(self.flow_id)), 2)

	def test_user_without_flow_access_cannot_read_or_roll_back(self):
		flow_api.publish_flow(self.flow_id)
		user = make_user(f"fv-none-{frappe.generate_hash(length=6)}@example.com", roles=[])
		frappe.set_user(user.name)
		with self.assertRaises(frappe.PermissionError):
			versions_api.list_flow_versions(self.flow_id)
		with self.assertRaises(frappe.PermissionError):
			versions_api.rollback_flow_version(self.flow_id, 1)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_list("Flow Version", filters={"flow": self.flow_id})

	def test_viewer_can_read_but_not_roll_back(self):
		flow_api.publish_flow(self.flow_id)
		user = make_user(f"fv-view-{frappe.generate_hash(length=6)}@example.com", roles=["Huf Viewer"])
		frappe.set_user(user.name)
		self.assertEqual(len(versions_api.list_flow_versions(self.flow_id)), 1)
		self.assertEqual(len(frappe.get_list("Flow Version", filters={"flow": self.flow_id})), 1)
		with self.assertRaises(frappe.PermissionError):
			versions_api.rollback_flow_version(self.flow_id, 1)
		with self.assertRaises(frappe.PermissionError):
			versions_api.restore_flow_version_to_draft(self.flow_id, 1)
