"""Pipeline persistence on a live bench: child DocType, hashes, trace, stale API, permissions, patch."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import indexer
from huf.ai.knowledge.api import inputs as inputs_api
from huf.ai.knowledge.pipeline.runner import source_pipeline_hash


def _source(**kw):
	doc = frappe.get_doc(
		{
			"doctype": "Knowledge Source",
			"source_name": kw.pop("source_name", frappe.generate_hash(length=8)),
			"knowledge_type": "sqlite_fts",
			**kw,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


class TestPipelinePersistence(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_default_source_gets_version_and_empty_stages(self):
		s = _source()
		self.assertEqual(s.pipeline_version, source_pipeline_hash(s))
		self.assertEqual(len(s.pipeline_stages), 0)

	def test_adding_noop_stage_changes_version(self):
		s = _source()
		before = s.pipeline_version
		s.append("pipeline_stages", {"stage": "noop", "phase": "preprocess", "enabled": 1, "on_error": "fail"})
		s.save(ignore_permissions=True)
		self.assertNotEqual(s.pipeline_version, before)

	def test_invalid_stage_rejected(self):
		s = _source()
		s.append("pipeline_stages", {"stage": "does_not_exist", "phase": "enrich"})
		with self.assertRaises(frappe.ValidationError):
			s.save(ignore_permissions=True)

	def test_bad_config_rejected(self):
		s = _source()
		s.append("pipeline_stages", {"stage": "noop", "phase": "preprocess", "config": '{"bogus": 1}'})
		with self.assertRaises(frappe.ValidationError):
			s.save(ignore_permissions=True)

	def _indexed_input(self, source):
		ki = frappe.get_doc(
			{"doctype": "Knowledge Input", "knowledge_source": source.name, "input_type": "Text", "text": "Hello world. " * 30}
		)
		ki.insert(ignore_permissions=True)
		return ki

	def test_process_records_hash_and_trace_and_stale_detection(self):
		s = _source()
		ki = self._indexed_input(s)
		res = indexer.process_knowledge_input(ki.name, skip_lock=True)
		self.assertEqual(res["status"], "success", res)
		ki.reload()
		self.assertEqual(ki.pipeline_config_hash, s.pipeline_version)
		trace = json.loads(ki.stage_trace)
		self.assertEqual([t["stage"] for t in trace], ["builtin:extract", "builtin:chunk"])
		self.assertEqual(inputs_api.get_pipeline_status(s.name)["stale_count"], 0)

		s.reload()
		s.append("pipeline_stages", {"stage": "noop", "phase": "preprocess"})
		s.save(ignore_permissions=True)
		status = inputs_api.get_pipeline_status(s.name)
		self.assertEqual(status["stale_count"], 1)
		self.assertEqual(status["stale_inputs"], [ki.name])

		indexer.process_knowledge_input(ki.name, skip_lock=True)
		ki.reload()
		self.assertEqual(ki.pipeline_config_hash, s.pipeline_version)
		self.assertEqual(inputs_api.get_pipeline_status(s.name)["stale_count"], 0)

	def test_input_without_hash_is_not_stale(self):
		s = _source()
		ki = self._indexed_input(s)
		frappe.db.set_value("Knowledge Input", ki.name, "status", "Indexed")
		self.assertEqual(inputs_api.get_pipeline_status(s.name)["stale_count"], 0)

	def test_permission_denied_without_read(self):
		s = _source()
		user = "pipeline-noperm@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "NP", "send_welcome_email": 0}).insert(
				ignore_permissions=True
			)
		frappe.set_user(user)
		with self.assertRaises(frappe.PermissionError):
			inputs_api.get_pipeline_status(s.name)

	def test_patch_idempotent(self):
		from huf.patches.v1 import backfill_knowledge_pipeline_version as patch

		s = _source()
		frappe.db.set_value("Knowledge Source", s.name, "pipeline_version", "")
		patch.execute()
		patch.execute()
		self.assertEqual(frappe.db.get_value("Knowledge Source", s.name, "pipeline_version"), source_pipeline_hash(s))
