# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Unit tests for deskai_default_skills. Frappe is mocked; no bench needed."""

import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

try:
	import frappe  # noqa: F401
except ImportError:
	_stub = types.ModuleType("frappe")
	_stub.logger = lambda *_a, **_k: types.SimpleNamespace(
		warning=lambda *a, **k: None, info=lambda *a, **k: None
	)
	sys.modules["frappe"] = _stub

_spec = importlib.util.spec_from_file_location(
	"deskai_default_skills", os.path.join(os.path.dirname(__file__), "deskai_default_skills.py")
)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def _fake_frappe(agent="Desk", attached=(), offered=(), installed=("huf_studio", "erpnext_setup_playbook")):
	agent_doc = mock.MagicMock()
	db = mock.MagicMock()
	db.get_single_value.return_value = agent
	db.exists.side_effect = lambda dt, name: dt == "Agent" or name in installed
	db.get_default.side_effect = lambda key: "1" if key in {mod._marker(s, agent) for s in offered} else None
	fr = mock.MagicMock()
	fr.db = db
	fr.get_all.return_value = list(attached)
	fr.get_doc.return_value = agent_doc
	return fr, agent_doc


class TestPendingSkills(unittest.TestCase):
	def test_skips_attached_and_offered(self):
		self.assertEqual(mod.pending_skills(set(), set()), list(mod.DEFAULT_DESKAI_SKILLS))
		self.assertEqual(mod.pending_skills({"huf_studio"}, set()), ["erpnext_setup_playbook", "huf_builder"])
		self.assertEqual(mod.pending_skills(set(), set(mod.DEFAULT_DESKAI_SKILLS)), [])


class TestAttach(unittest.TestCase):
	def test_attaches_studio_and_playbook_once(self):
		fr, agent = _fake_frappe()
		with mock.patch.object(mod, "frappe", fr):
			self.assertEqual(mod.attach_default_deskai_skills(), ["huf_studio", "erpnext_setup_playbook"])
		rows = [c.args[1]["skill"] for c in agent.append.call_args_list]
		self.assertEqual(rows, ["huf_studio", "erpnext_setup_playbook"])
		agent.save.assert_called_once()
		self.assertEqual(fr.db.set_default.call_count, 2)

	def test_removed_skill_is_not_reattached(self):
		fr, agent = _fake_frappe(offered=("huf_studio", "erpnext_setup_playbook"))
		with mock.patch.object(mod, "frappe", fr):
			self.assertEqual(mod.attach_default_deskai_skills(), [])
		agent.save.assert_not_called()

	def test_uninstalled_skill_retried_later(self):
		fr, agent = _fake_frappe(installed=("erpnext_setup_playbook",))
		with mock.patch.object(mod, "frappe", fr):
			self.assertEqual(mod.attach_default_deskai_skills(), ["erpnext_setup_playbook"])
		fr.db.set_default.assert_called_once()

	def test_builder_skill_waits_for_builder(self):
		skills = mod.DEFAULT_DESKAI_SKILLS
		fr, _ = _fake_frappe(installed=skills)
		with mock.patch.object(mod, "frappe", fr):
			self.assertNotIn("huf_builder", mod.attach_default_deskai_skills())
		fr, _ = _fake_frappe(installed=(*skills, "Builder Page"))
		with mock.patch.object(mod, "frappe", fr):
			self.assertEqual(mod.attach_default_deskai_skills(), list(skills))

	def test_no_default_agent(self):
		fr, agent = _fake_frappe(agent=None)
		with mock.patch.object(mod, "frappe", fr):
			self.assertEqual(mod.attach_default_deskai_skills(), [])


if __name__ == "__main__":
	unittest.main()
