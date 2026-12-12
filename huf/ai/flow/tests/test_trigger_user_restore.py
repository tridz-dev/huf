"""Flow triggers must hand the calling process back to its previous user (pure mocks, no site)."""

import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.flow import triggers


def _fake_modules(engine):
	entry = MagicMock()
	entry.apply_entry_policy.return_value = None
	runs = types.ModuleType("huf.ai.flow.runs")
	runs.entry = entry
	return {"huf.ai.flow.engine": engine, "huf.ai.flow.runs": runs, "huf.ai.flow.runs.entry": entry}


class TestTriggerUserRestore(unittest.TestCase):
	def setUp(self):
		self.fr = MagicMock()
		self.fr.session = SimpleNamespace(user="caller@example.com")
		self.fr.flags = SimpleNamespace(huf_flow_run_origin=False)

		def set_user(user):
			self.fr.session.user = user

		self.fr.set_user.side_effect = set_user
		self.fr.db.get_value.side_effect = lambda dt, *a, **k: "Active" if dt == "Flow Definition" else 1
		p = patch.object(triggers, "frappe", self.fr)
		p.start()
		self.addCleanup(p.stop)

	def _engine(self, seen=None, boom=False):
		engine = MagicMock()
		engine.create_flow_run.return_value = MagicMock(current_node_id="n1")

		def run(_name):
			if seen is not None:
				seen.append(self.fr.session.user)
			if boom:
				raise RuntimeError("boom")

		engine.run_flow.side_effect = run
		return engine

	def test_inline_start_restores_user(self):
		seen = []
		with patch.dict(sys.modules, _fake_modules(self._engine(seen))):
			triggers.start_flow_run("F", {}, "manual", "n1", user="owner@example.com", enqueue=False)
		self.assertEqual(seen, ["owner@example.com"])
		self.assertEqual(self.fr.session.user, "caller@example.com")

	def test_inline_start_restores_user_on_error(self):
		with patch.dict(sys.modules, _fake_modules(self._engine(boom=True))):
			with self.assertRaises(RuntimeError):
				triggers.start_flow_run("F", {}, "manual", "n1", user="owner@example.com", enqueue=False)
		self.assertEqual(self.fr.session.user, "caller@example.com")

	def test_enqueue_keeps_flow_user(self):
		with (
			patch.dict(sys.modules, _fake_modules(self._engine())),
			patch.object(self.fr, "enqueue") as enq,
		):
			triggers.start_flow_run("F", {}, "manual", "n1", user="owner@example.com", enqueue=True)
		enq.assert_called_once()
		self.assertEqual(self.fr.session.user, "owner@example.com")

	def test_trigger_job_restores_user_and_origin_flag(self):
		seen = []
		with (
			patch.dict(sys.modules, _fake_modules(self._engine(seen))),
		):
			triggers.run_trigger_job("F", {}, "manual", "n1", "owner@example.com")
		self.assertEqual(seen, ["owner@example.com"])
		self.assertEqual(self.fr.session.user, "caller@example.com")
		self.assertFalse(self.fr.flags.huf_flow_run_origin)

	def test_trigger_job_skips_disabled_or_guest_owner(self):
		for run_as, enabled in (("off@example.com", 0), ("Guest", 1)):
			self.fr.db.get_value.side_effect = lambda dt, *a, e=enabled, **k: (
				"Active" if dt == "Flow Definition" else e
			)
			with patch.object(triggers, "start_flow_run") as start:
				triggers.run_trigger_job("F", {}, "manual", "n1", run_as)
			self.fr.set_user.assert_not_called()
			start.assert_not_called()
