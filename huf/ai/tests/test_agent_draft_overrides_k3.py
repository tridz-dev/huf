# Track-Item: K3-ST-7
"""Unsaved knowledge / MCP server / skill edits must reach Try (draft test) runs.

Real-bench tests: no model call is made. The saved Agent must never change.

Run: bench --site <site> run-tests --module huf.ai.tests.test_agent_draft_overrides_k3
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.agent import agent_form_api, integration
from huf.ai.agent.draft_context import agent_rows, current_draft_agent, draft_agent_context
from huf.ai.knowledge.tool import _get_allowed_knowledge_sources, handle_get_knowledge_sources
from huf.ai.skills.loader import get_agent_skill_mcp_servers, get_agent_skills
from huf.testing.factories import make_agent, make_knowledge_source, make_mcp_server


def _make_skill(mcp_server=None):
	doc = frappe.get_doc({
		"doctype": "Skill", "title": f"K3 skill {frappe.generate_hash(length=6)}", "status": "Active",
		"source_type": "Local",
	})
	if mcp_server:
		doc.append("skill_mcp_servers", {"mcp_server": mcp_server, "enabled": 1})
	doc.insert(ignore_permissions=True)
	return doc


class TestDraftOverridesK3(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.agent = make_agent()
		self.ks = make_knowledge_source()
		self.mcp = make_mcp_server()
		self.skill = _make_skill(mcp_server=self.mcp.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _draft(self, overrides):
		cleaned = agent_form_api._clean_overrides(overrides)
		agent_form_api._validate_draft_overrides(cleaned)
		return cleaned, agent_form_api.apply_draft_overrides(frappe.get_doc("Agent", self.agent.name), cleaned)

	def test_fields_are_whitelisted(self):
		for f in ("agent_knowledge", "agent_mcp_server", "agent_skill"):
			self.assertIn(f, agent_form_api.DRAFT_OVERRIDE_FIELDS)

	def test_apply_builds_rows_without_saving(self):
		_, doc = self._draft({
			"agent_knowledge": [{"knowledge_source": self.ks.name, "mode": "Optional", "evil": 1}],
			"agent_mcp_server": [{"mcp_server": self.mcp.name}],
			"agent_skill": [{"skill": self.skill.name, "mode": "Mandatory"}],
		})
		self.assertEqual([r.knowledge_source for r in doc.agent_knowledge], [self.ks.name])
		self.assertEqual([r.mcp_server for r in doc.agent_mcp_server], [self.mcp.name])
		self.assertEqual([r.skill for r in doc.agent_skill], [self.skill.name])
		self.assertEqual([r.enabled for r in doc.agent_knowledge], [1])  # a row sent without "enabled" is on
		self.assertEqual([r.enabled for r in doc.agent_mcp_server], [1])
		_, off = self._draft({"agent_knowledge": [{"knowledge_source": self.ks.name, "enabled": 0}]})
		self.assertEqual([r.enabled for r in off.agent_knowledge], [0])
		saved = frappe.get_doc("Agent", self.agent.name)
		self.assertEqual(len(saved.agent_knowledge), 0)
		self.assertEqual(len(saved.agent_mcp_server), 0)
		self.assertEqual(len(saved.agent_skill), 0)
		self.assertEqual(frappe.db.count("Agent Knowledge", {"parent": self.agent.name}), 0)

	def test_loaders_see_draft_only_inside_context(self):
		_, doc = self._draft({
			"agent_knowledge": [{"knowledge_source": self.ks.name, "mode": "Optional"}],
			"agent_skill": [{"skill": self.skill.name, "mode": "Mandatory"}],
		})
		name = self.agent.name
		self.assertEqual(_get_allowed_knowledge_sources(name), [])
		self.assertEqual(get_agent_skills(name), [])
		with draft_agent_context(doc):
			self.assertIs(current_draft_agent(name), doc)
			self.assertIn(self.ks.name, _get_allowed_knowledge_sources(name))
			self.assertIn(self.ks.name, handle_get_knowledge_sources(name))
			self.assertEqual([s.name for s in get_agent_skills(name)], [self.skill.name])
			self.assertEqual(get_agent_skill_mcp_servers(name), [self.mcp.name])
			self.assertEqual([r.knowledge_source for r in agent_rows(name, "agent_knowledge")], [self.ks.name])
			# a different agent is untouched
			self.assertIsNone(current_draft_agent("some-other-agent"))
		self.assertIsNone(current_draft_agent(name))
		self.assertEqual(_get_allowed_knowledge_sources(name), [])

	def test_draft_can_remove_saved_rows(self):
		doc = frappe.get_doc("Agent", self.agent.name)
		doc.append("agent_knowledge", {"knowledge_source": self.ks.name, "mode": "Mandatory"})
		doc.save(ignore_permissions=True)
		_, draft = self._draft({"agent_knowledge": []})
		self.assertEqual(_get_allowed_knowledge_sources(self.agent.name), [self.ks.name])
		with draft_agent_context(draft):
			self.assertEqual(_get_allowed_knowledge_sources(self.agent.name), [])
		self.assertEqual(frappe.db.count("Agent Knowledge", {"parent": self.agent.name}), 1)

	def test_execute_wrapper_sets_and_resets_context(self):
		seen = {}

		def fake_impl(*a, **kw):
			seen["doc"] = current_draft_agent(self.agent.name)
			return {}

		cleaned, _ = self._draft({"agent_knowledge": [{"knowledge_source": self.ks.name, "mode": "Optional"}]})
		with patch.object(integration, "_execute_agent_run_impl", fake_impl):
			integration._execute_agent_run(
				agent_name=self.agent.name, run_id="x", conversation_id="y", draft_overrides=cleaned
			)
			self.assertEqual([r.knowledge_source for r in seen["doc"].agent_knowledge], [self.ks.name])
			self.assertIsNone(current_draft_agent(self.agent.name))
			seen.clear()
			integration._execute_agent_run(agent_name=self.agent.name, run_id="x", conversation_id="y")
			self.assertIsNone(seen["doc"])

	def test_unnamed_lookup_never_returns_the_draft(self):
		_, doc = self._draft({"agent_knowledge": []})
		with draft_agent_context(doc):
			self.assertIsNone(current_draft_agent(None))
			self.assertIsNone(current_draft_agent(""))

	def test_draft_survives_the_sync_to_async_thread_bridge(self):
		"""_run_async_safely hops to a worker thread when a loop is running; the draft must follow."""
		import asyncio

		_, doc = self._draft({"agent_knowledge": [{"knowledge_source": self.ks.name, "mode": "Optional"}]})
		name = self.agent.name
		seen = {}

		async def inner():
			seen["sources"] = _get_allowed_knowledge_sources(name)
			seen["draft"] = current_draft_agent(name)
			return "ok"

		async def outer():
			# a loop is running here, so the bridge takes the thread path
			return integration._run_async_safely(inner())

		with patch("frappe.init"), patch("frappe.connect"), patch("frappe.destroy"), patch("frappe.set_user"), \
			draft_agent_context(doc):
			self.assertEqual(asyncio.run(outer()), "ok")
		self.assertIs(seen["draft"], doc)

	def test_thread_bridge_never_shares_the_parents_frappe_local(self):
		"""The worker must not run in a copy of the parent's context: its session stays its own."""
		import asyncio

		_, doc = self._draft({"agent_knowledge": []})
		parent_user = frappe.session.user
		seen = {}

		def fake_set_user(user):
			frappe.local.session = frappe._dict(user="worker-" + str(user))
			seen["worker_user"] = frappe.local.session.user

		async def inner():
			return "ok"

		async def outer():
			return integration._run_async_safely(inner())

		with patch("frappe.init"), patch("frappe.connect"), patch("frappe.destroy"), \
			patch("frappe.set_user", fake_set_user), draft_agent_context(doc):
			self.assertEqual(asyncio.run(outer()), "ok")
		self.assertTrue(seen["worker_user"].startswith("worker-"))
		self.assertEqual(frappe.session.user, parent_user)

	def test_run_resolves_draft_sources_and_mcp_end_to_end(self):
		"""Only the model call is faked: what the run's loaders resolve must be the draft's rows."""
		saved = frappe.get_doc("Agent", self.agent.name)
		saved.append("agent_knowledge", {"knowledge_source": self.ks.name, "mode": "Optional"})
		saved.save(ignore_permissions=True)
		cleaned, _ = self._draft({
			"agent_knowledge": [],
			"agent_mcp_server": [{"mcp_server": self.mcp.name}],
			"agent_skill": [{"skill": self.skill.name, "mode": "Mandatory"}],
		})
		seen = {}

		def fake_impl(*a, **kw):
			import asyncio

			async def inner():
				return (
					_get_allowed_knowledge_sources(self.agent.name),
					get_agent_skill_mcp_servers(self.agent.name),
					[r.mcp_server for r in agent_rows(self.agent.name, "agent_mcp_server")],
				)

			async def outer():
				return integration._run_async_safely(inner())

			seen["resolved"] = asyncio.run(outer())
			return {}

		# The bridge worker gets its own, nearly empty frappe.local; a real init()+connect() would fill
		# in the site, db, caches and meta. Those are stubbed here, so stand in for them by handing
		# the worker the test's own values (session and flags stay the worker's own copies).
		from frappe.utils.local import _contextvar

		parent_state = dict(_contextvar.get())

		def fake_init(*a, **kw):
			for key, value in parent_state.items():
				if key not in ("session", "flags"):
					setattr(frappe.local, key, value)

		with patch("frappe.init", fake_init), patch("frappe.connect"), patch("frappe.destroy"), \
			patch("frappe.set_user"), patch.object(integration, "_execute_agent_run_impl", fake_impl):
			integration._execute_agent_run(
				agent_name=self.agent.name, run_id="x", conversation_id="y", draft_overrides=cleaned
			)
		sources, skill_mcp, rows = seen["resolved"]
		self.assertEqual(sources, [])  # the draft removed the saved source; it must not be searchable
		self.assertEqual(skill_mcp, [self.mcp.name])
		self.assertEqual(rows, [self.mcp.name])

	def test_validation(self):
		bad = [
			{"agent_knowledge": "nope"},
			{"agent_knowledge": [{"mode": "Optional"}]},
			{"agent_knowledge": [{"knowledge_source": 5}]},
			{"agent_mcp_server": [self.mcp.name, self.mcp.name]},
			{"agent_skill": {"skill": self.skill.name}},
			{"agent_skill": "[not json"},
		]
		for payload in bad:
			with self.assertRaises(frappe.ValidationError, msg=str(payload)):
				agent_form_api._clean_overrides(payload)
		for payload in (
			{"agent_knowledge": [{"knowledge_source": "no-such-source"}]},
			{"agent_mcp_server": ["no-such-mcp"]},
			{"agent_skill": [{"skill": "no-such-skill", "mode": "Optional"}]},
		):
			with self.assertRaises(frappe.ValidationError, msg=str(payload)):
				agent_form_api._validate_draft_overrides(agent_form_api._clean_overrides(payload))
		# string names and JSON strings are accepted
		ok = agent_form_api._clean_overrides({"agent_mcp_server": f'["{self.mcp.name}"]'})
		self.assertEqual(ok["agent_mcp_server"], [{"mcp_server": self.mcp.name}])
