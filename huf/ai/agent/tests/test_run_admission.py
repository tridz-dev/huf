# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Opt-in run admission cap: T0 decision tests with fakes, T1 against Agent Run rows.

    bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_run_admission
"""

import unittest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import run_admission as admission

OFF = {"active": 0, "per_agent": 0, "queued": 0}


def fake_counter(active=0, queued=0, per_agent=0):
	calls = []

	def counter(states, agent=None):
		calls.append((states, agent))
		if agent:
			return per_agent
		return queued if tuple(states) == ("Queued",) else active

	counter.calls = calls
	return counter


class TestDecide(unittest.TestCase):
	def test_all_off_never_counts(self):
		counter = fake_counter(active=999, queued=999)
		self.assertIsNone(admission.decide({**OFF, "agent": "a"}, counter))
		self.assertEqual(counter.calls, [])

	def test_global_cap(self):
		conf = {**OFF, "active": 3}
		self.assertIsNone(admission.decide(conf, fake_counter(active=2)))
		self.assertIn("busy", admission.decide(conf, fake_counter(active=3)))

	def test_per_agent_cap_needs_agent(self):
		conf = {**OFF, "per_agent": 1, "agent": "a"}
		self.assertIsNone(admission.decide(conf, fake_counter(per_agent=0)))
		self.assertIn("This agent is busy", admission.decide(conf, fake_counter(per_agent=1)))
		self.assertIsNone(admission.decide({**OFF, "per_agent": 1}, fake_counter(per_agent=5)))

	def test_queue_depth_cap(self):
		conf = {**OFF, "queued": 2}
		self.assertIsNone(admission.decide(conf, fake_counter(queued=1)))
		self.assertIn("waiting in the queue", admission.decide(conf, fake_counter(queued=2)))

	def test_limits_parse_site_config(self):
		with patch.object(frappe, "conf", frappe._dict(huf_max_active_agent_runs="4", huf_max_queued_agent_runs=-1)):
			self.assertEqual(admission.limits(), {"active": 4, "per_agent": 0, "queued": 0})

	def test_child_runs_exempt_and_unset_is_noop(self):
		with patch.object(frappe, "conf", frappe._dict(huf_max_active_agent_runs=1)), patch.object(
			admission, "_count_runs", return_value=9
		):
			self.assertIsNone(admission.admission_message("a", is_child=True))
			self.assertIsNotNone(admission.admission_message("a"))
		with patch.object(frappe, "conf", frappe._dict()):
			self.assertIsNone(admission.admission_message("a"))


class TestAdmissionRows(IntegrationTestCase):
	"""T1: slots come from Agent Run rows, so finishing or failing a run frees its slot."""

	def setUp(self):
		self.agent = frappe.db.get_value("Agent", {}, "name")
		if not self.agent:
			self.skipTest("no Agent on this site")
		self.created = []

	def tearDown(self):
		frappe.db.rollback()

	def _run(self, status, **extra):
		now = frappe.utils.now()
		doc = frappe.get_doc(
			{
				"doctype": "Agent Run",
				"agent": self.agent,
				"status": status,
				"creation": now,
				"modified": now,
				"owner": "Administrator",
				"modified_by": "Administrator",
				**extra,
			}
		)
		doc.db_insert()
		self.created.append(doc.name)
		return doc.name

	def test_cap_frees_on_completion_and_ignores_eval(self):
		before = admission._count_runs(admission.ACTIVE_STATES)
		cap = {"huf_max_active_agent_runs": before + 2}
		with patch.object(frappe, "conf", frappe._dict(cap)):
			first = self._run("Started")
			self.assertIsNone(admission.admission_message(self.agent))
			self._run("Queued")
			self.assertIn("busy", admission.admission_message(self.agent))
			self._run("Started", run_kind="eval")  # eval runs do not count
			self.assertEqual(admission._count_runs(admission.ACTIVE_STATES), before + 2)
			frappe.db.set_value("Agent Run", first, "status", "Failed")  # crash/failure releases
			self.assertIsNone(admission.admission_message(self.agent))

	def test_queue_depth_counts_only_queued(self):
		queued = admission._count_runs(("Queued",))
		with patch.object(frappe, "conf", frappe._dict(huf_max_queued_agent_runs=queued + 1)):
			self._run("Started")
			self.assertIsNone(admission.admission_message(self.agent))
			self._run("Queued")
			self.assertIn("waiting in the queue", admission.admission_message(self.agent))

	def test_old_rows_are_not_counted(self):
		before = admission._count_runs(admission.ACTIVE_STATES)
		name = self._run("Started")
		old = frappe.utils.add_to_date(None, seconds=-(admission.STALE_SECONDS + 3600))
		frappe.db.set_value("Agent Run", name, "creation", old, update_modified=False)
		self.assertEqual(admission._count_runs(admission.ACTIVE_STATES), before)
