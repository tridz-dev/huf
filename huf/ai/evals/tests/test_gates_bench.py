"""Real-bench tests for publication gates and Agent Config Snapshots (T04-PR9 / PR9a).
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_gates_bench
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from huf.ai.evals import gates
from huf.huf.doctype.agent_config_snapshot import agent_config_snapshot as acs
from huf.testing.factories import make_agent

STRANGER = "evals_gate_stranger@example.com"
MANAGER = "evals_gate_manager@example.com"


def _user(email, role=None):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "G", "send_welcome_email": 0}
		).insert()
	if role:
		frappe.get_doc("User", email).add_roles(role)


class TestGatesBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 1)
		_user(STRANGER)
		_user(MANAGER, "Huf Manager")
		self.agent = make_agent()
		self.ds = frappe.get_doc(
			{"doctype": "Evaluation Dataset", "dataset_name": "t04pr9-" + frappe.generate_hash(length=6)}
		).insert()
		frappe.get_doc(
			{"doctype": "Evaluation Case", "dataset": self.ds.name, "case_id": "c0", "input_prompt": "hi"}
		).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	# ---------------------------------------------------------------- helpers
	def _gated(self):
		frappe.db.set_value("Agent", self.agent.name, "publication_mode", "gated")

	def _gate(self, **kw):
		doc = {
			"doctype": "Evaluation Gate",
			"agent": self.agent.name,
			"datasets": self.ds.name,
			"min_pass_rate": 80,
		}
		doc.update(kw)
		return frappe.get_doc(doc).insert()

	def _run(self, config_hash, pass_rate, status="Completed", hours_ago=0, cost=0):
		return frappe.get_doc(
			{
				"doctype": "Evaluation Run",
				"dataset": self.ds.name,
				"agent": self.agent.name,
				"trigger": "pre_publish",
				"status": status,
				"triggered_by": "Administrator",
				"config_hash": config_hash,
				"pass_rate": pass_rate,
				"total_cost": cost,
				"ended": add_to_date(now_datetime(), hours=-hours_ago),
			}
		).insert()

	def _hash(self):
		return acs.hash_config(acs.capture_config(frappe.get_doc("Agent", self.agent.name)))

	# ---------------------------------------------------------------- PR9a: backwards compatible default
	def test_default_publication_mode_is_off_and_publish_refused(self):
		self.assertEqual(frappe.db.get_value("Agent", self.agent.name, "publication_mode"), "off")
		with self.assertRaises(frappe.ValidationError):
			acs.publish_agent(self.agent.name)
		self.assertEqual(frappe.db.count("Agent Config Snapshot", {"agent": self.agent.name}), 0)

	def test_editing_off_agent_creates_no_snapshot(self):
		agent = frappe.get_doc("Agent", self.agent.name)
		agent.description = "changed"
		agent.save()
		self.assertEqual(frappe.db.count("Agent Config Snapshot", {"agent": self.agent.name}), 0)

	def test_publish_without_gates_creates_versioned_snapshots(self):
		self._gated()
		out = acs.publish_agent(self.agent.name)
		self.assertEqual(out["status"], "published")
		first = frappe.get_doc("Agent Config Snapshot", out["snapshot"])
		self.assertEqual((first.version, first.status, first.config_hash), (1, "published", self._hash()))
		self.assertEqual(acs.publish_agent(self.agent.name)["status"], "unchanged")
		frappe.db.set_value("Agent", self.agent.name, "description", "v2")
		second = acs.publish_agent(self.agent.name)
		self.assertEqual(frappe.db.get_value("Agent Config Snapshot", second["snapshot"], "version"), 2)
		self.assertEqual(frappe.db.get_value("Agent Config Snapshot", first.name, "status"), "superseded")
		self.assertEqual(
			frappe.db.get_value("Agent", self.agent.name, "published_snapshot"), second["snapshot"]
		)

	def test_rollback_restores_config(self):
		self._gated()
		first = acs.publish_agent(self.agent.name)["snapshot"]
		frappe.db.set_value("Agent", self.agent.name, "description", "broken")
		acs.publish_agent(self.agent.name)
		acs.rollback_agent(self.agent.name, first)
		agent = frappe.get_doc("Agent", self.agent.name)
		self.assertNotEqual(agent.description, "broken")
		self.assertEqual(agent.published_snapshot, first)
		self.assertEqual(frappe.db.get_value("Agent Config Snapshot", first, "status"), "published")

	def test_rollback_rejects_draft_and_foreign_snapshot(self):
		self._gated()
		draft = acs.create_draft(frappe.get_doc("Agent", self.agent.name))
		with self.assertRaises(frappe.ValidationError):
			acs.rollback_agent(self.agent.name, draft.name)
		other = make_agent()
		frappe.db.set_value("Agent", other.name, "publication_mode", "gated")
		foreign = acs.publish_agent(other.name)["snapshot"]
		with self.assertRaises(frappe.ValidationError):
			acs.rollback_agent(self.agent.name, foreign)

	def test_publish_permission_denied_for_stranger(self):
		self._gated()
		frappe.set_user(STRANGER)
		with self.assertRaises(frappe.PermissionError):
			acs.publish_agent(self.agent.name)

	def test_snapshot_config_is_immutable(self):
		self._gated()
		snap = frappe.get_doc("Agent Config Snapshot", acs.publish_agent(self.agent.name)["snapshot"])
		snap.config_json = "{}"
		with self.assertRaises(frappe.ValidationError):
			snap.save(ignore_permissions=True)

	# ---------------------------------------------------------------- PR9: gates
	def test_gate_validation(self):
		with self.assertRaises(frappe.ValidationError):
			self._gate(datasets="missing-ds")
		with self.assertRaises(frappe.ValidationError):
			self._gate(required_metrics='{"pass_rate": "high"}')
		with self.assertRaises(frappe.ValidationError):
			self._gate(min_pass_rate=150)

	def test_missing_run_is_started_and_publish_pending(self):
		self._gated()
		self._gate()
		with patch("frappe.enqueue") as enq:
			out = acs.publish_agent(self.agent.name)
		self.assertEqual(out["status"], "pending")
		enq.assert_called_once()
		run = out["report"]["gates"][0]["datasets"][0]["run"]
		self.assertEqual(frappe.db.get_value("Evaluation Run", run, "config_hash"), self._hash())
		self.assertEqual(frappe.db.get_value("Evaluation Run", run, "trigger"), "pre_publish")
		self.assertFalse(frappe.db.get_value("Agent", self.agent.name, "published_snapshot"))
		# A second publish while the run is queued reuses it instead of starting another.
		with patch("frappe.enqueue") as enq:
			self.assertEqual(acs.publish_agent(self.agent.name)["status"], "pending")
		enq.assert_not_called()

	def test_fresh_passing_run_is_reused_and_publishes(self):
		self._gated()
		self._gate()
		self._run(self._hash(), 90)
		out = acs.publish_agent(self.agent.name)
		self.assertEqual(out["status"], "published")
		self.assertEqual(
			json.loads(frappe.db.get_value("Agent Config Snapshot", out["snapshot"], "gate_report"))[
				"status"
			],
			"pass",
		)

	def test_stale_run_is_not_reused(self):
		self._gated()
		self._gate(gate_ttl_hours=1)
		self._run(self._hash(), 90, hours_ago=5)
		with patch("frappe.enqueue"):
			self.assertEqual(acs.publish_agent(self.agent.name)["status"], "pending")

	def test_run_for_other_config_hash_is_not_reused(self):
		self._gated()
		self._gate()
		self._run("deadbeef", 100)
		with patch("frappe.enqueue"):
			self.assertEqual(acs.publish_agent(self.agent.name)["status"], "pending")

	def test_failing_block_gate_refuses_publish(self):
		self._gated()
		self._gate()
		self._run(self._hash(), 50)
		with self.assertRaises(frappe.ValidationError):
			acs.publish_agent(self.agent.name)
		self.assertFalse(frappe.db.get_value("Agent", self.agent.name, "published_snapshot"))

	def test_warn_gate_publishes_with_warning(self):
		self._gated()
		gate = self._gate(mode="warn")
		self._run(self._hash(), 50)
		out = acs.publish_agent(self.agent.name)
		self.assertEqual(out["status"], "published")
		self.assertEqual(out["report"]["warnings"], [gate.name])

	def test_override_requires_capability_and_is_audited(self):
		self._gated()
		self._gate()
		self._run(self._hash(), 50)
		frappe.set_user(MANAGER)  # Huf Manager: can edit agents, lacks evals.override
		with self.assertRaises(frappe.PermissionError):
			acs.publish_agent(self.agent.name, override_reason="hotfix")
		frappe.set_user("Administrator")
		out = acs.publish_agent(self.agent.name, override_reason="hotfix")
		self.assertEqual(out["status"], "published")
		self.assertEqual(
			frappe.db.get_value("Agent Config Snapshot", out["snapshot"], "override_reason"), "hotfix"
		)
		self.assertTrue(
			frappe.db.exists(
				"Comment",
				{
					"reference_doctype": "Agent",
					"reference_name": self.agent.name,
					"content": ["like", "%hotfix%"],
				},
			)
		)

	def test_regression_against_published_baseline(self):
		self._gated()
		acs.publish_agent(self.agent.name)  # no gate yet: baseline v1 published
		self._run(self._hash(), 100)
		self._gate(min_pass_rate=0, max_regression=5)
		frappe.db.set_value("Agent", self.agent.name, "description", "v2")
		self._run(self._hash(), 80)
		with self.assertRaises(frappe.ValidationError):
			acs.publish_agent(self.agent.name)

	def test_cost_limit(self):
		self._gated()
		self._gate(min_pass_rate=0, max_cost_per_run=1)
		self._run(self._hash(), 100, cost=3)
		with self.assertRaises(frappe.ValidationError):
			acs.publish_agent(self.agent.name)

	def test_gates_fail_closed_when_evals_disabled(self):
		self._gated()
		self._gate()
		frappe.db.set_single_value("Agent Settings", "huf_evals_enabled", 0)
		snap = acs.create_draft(frappe.get_doc("Agent", self.agent.name))
		self.assertEqual(gates.check_gate(self.agent.name, snap)["status"], "fail")

	def test_disabled_gate_is_ignored(self):
		self._gated()
		self._gate(enabled=0)
		self.assertEqual(acs.publish_agent(self.agent.name)["status"], "published")
