# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Q-46: a plan skips a Flow's checks when the ledger shows it unchanged, and falls back to the full path otherwise."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.config import kind as flow_kind
from huf.ai.flow.tests.test_config_flow_kind import _manifest, _parse
from huf.api.v1.config import engine, options
from huf.api.v1.config.options import PlanOptions

NAME = "cfgflow-q46"
BUNDLE = "cfgflow/q46"


class TestUnchangedFastPath(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._cleanup()
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		frappe.db.rollback()
		for name in frappe.get_all("Flow Definition", filters={"flow_id": ["like", "cfgflow-q46%"]}, pluck="name"):
			frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Resource", filters={"resource_name": ["like", "cfgflow-q46%"]}, pluck="name"):
			frappe.delete_doc("Huf Config Resource", name, force=True, ignore_permissions=True)
		for name in frappe.get_all("Huf Config Revision", filters={"bundle": BUNDLE}, pluck="name"):
			frappe.delete_doc("Huf Config Revision", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def _plan(self, *manifests, **opts):
		return engine.plan(_parse(*manifests), PlanOptions(bundle=BUNDLE, **opts), save=False)

	def _checks(self, *manifests, **opts):
		"""(plan, how many times the Flow validator ran)."""
		with patch.object(flow_kind.FlowApplier, "issues", autospec=True, side_effect=lambda self, m, s=frozenset(): []) as spy:
			result = self._plan(*manifests, **opts)
		return result, spy.call_count

	def test_unchanged_flow_skips_its_checks_and_keeps_the_plan_id(self):
		m = _manifest(NAME, publish=True)
		applied = engine.apply(_parse(m), opts=PlanOptions(bundle=BUNDLE))
		self.assertTrue(applied["applied"], applied)
		frappe.db.commit()

		fast, calls = self._checks(m)
		self.assertEqual(calls, 0)
		item = fast["items"][0]
		self.assertEqual((item["action"], item.get("unchanged")), ("noop", True))
		full, calls = self._checks(m, full_check=True)
		self.assertEqual(calls, 1)
		self.assertEqual(full["items"][0]["action"], "noop")
		self.assertNotIn("unchanged", full["items"][0])
		self.assertEqual(fast["plan_id"], full["plan_id"])
		again = engine.apply(_parse(m), opts=PlanOptions(bundle=BUNDLE))
		self.assertEqual((again["summary"]["noop"], again["revision_created"]), (1, False))

	def test_a_changed_manifest_or_an_edited_record_takes_the_full_path(self):
		m = _manifest(NAME, publish=True)
		engine.apply(_parse(m), opts=PlanOptions(bundle=BUNDLE))
		frappe.db.commit()
		changed = _manifest(NAME, publish=True, description="now different")
		result, calls = self._checks(changed)
		self.assertEqual((calls, result["items"][0]["action"]), (1, "update"))

		docname = result["items"][0]["docname"]
		frappe.db.set_value("Flow Definition", docname, "status", "Draft", update_modified=True)  # edited in Desk
		frappe.db.commit()
		result, calls = self._checks(m)
		self.assertEqual(calls, 1)
		self.assertEqual(result["items"][0]["action"], "update")  # the Desk edit is drift, reported as before

	def test_a_record_never_applied_by_the_engine_takes_the_full_path(self):
		result, calls = self._checks(_manifest(NAME))
		self.assertEqual((calls, result["items"][0]["action"]), (1, "create"))

	def test_full_check_is_a_request_option(self):
		self.assertTrue(options.parse_options({"full_check": "true"}, []).full_check)
		self.assertTrue(options.parse_options({"fullCheck": True}, []).full_check)
		self.assertFalse(options.parse_options({}, []).full_check)
