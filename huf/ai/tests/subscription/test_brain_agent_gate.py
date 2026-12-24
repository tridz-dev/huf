"""What an agent may send to a connected computer: its switch and the run owner's access. No DB writes."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import frappe

import huf
from huf.ai.subscription.brain import context as brain_context
from huf.ai.subscription.brain import executor
from huf.ai.tests.subscription.test_brain_executor import OWNER, BrainExecutorCase
from huf.api.v1.brains import endpoints
from huf.api.v1.context import AuthMode, RequestContext

ADMIN = "Administrator"
NOT_ENABLED = "This agent is not enabled for connected computers"


def _saved_agent(**changes):
	values = {
		"name": "AGENT",
		"owner": "someone.else@example.com",
		"allow_guest": 0,
		"allow_all_users": 1,
		"allowed_users": [],
		"allowed_roles": [],
		"allow_connected_computers": 1,
	}
	return frappe._dict({**values, **changes})


class TestAgentSwitchField(unittest.TestCase):
	def test_switch_is_a_check_that_is_off_by_default(self):
		path = Path(huf.__file__).parent / "huf" / "doctype" / "agent" / "agent.json"
		schema = json.loads(path.read_text())
		field = next(f for f in schema["fields"] if f["fieldname"] == "allow_connected_computers")
		self.assertEqual(
			(field["fieldtype"], field["default"], field["label"]),
			("Check", "0", "Allow on connected computers"),
		)
		self.assertIn("allow_connected_computers", schema["field_order"])


class GateCase(BrainExecutorCase):
	"""The real context builders run; only the saved agent, roles and the text sources are faked."""

	def setUp(self):
		super().setUp()
		self.saved = _saved_agent()
		self.get_doc = mock.Mock(side_effect=lambda *_args: self.saved)
		self.prompt = mock.Mock(return_value="be brief")
		self.skills = mock.Mock(return_value="skill text")
		self.sources = mock.Mock(return_value={"context_text": "facts"})
		self.set_user = mock.Mock(side_effect=lambda user: setattr(frappe.session, "user", user))
		for patcher in (
			mock.patch.object(executor, "build_instructions", brain_context.build_instructions),
			mock.patch.object(executor, "build_knowledge", brain_context.build_knowledge),
			mock.patch.object(executor, "acting_as", brain_context.acting_as),
			mock.patch.object(frappe, "get_doc", self.get_doc),
			mock.patch.object(frappe, "get_roles", lambda user=None: ["System Manager"] if user == ADMIN else ["All"]),
			mock.patch.object(frappe, "set_user", self.set_user),
			mock.patch("huf.permissions.has_capability", mock.Mock(return_value=False)),
			mock.patch("huf.ai.prompt_resolver.resolve_prompt", self.prompt),
			mock.patch("huf.ai.skills.loader.get_skill_instructions", self.skills),
			mock.patch("huf.ai.skills.loader.get_skill_prompts", mock.Mock(return_value=[])),
			mock.patch("huf.ai.knowledge.context_builder.build_knowledge_context", self.sources),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def run_turn(self, **changes):
		agent = frappe._dict(name="AGENT", agent_name="AGENT", model="MODEL", allow_connected_computers=1)
		return super().run_turn(**{"agent_doc": agent, **changes})

	def assert_refused(self, result, text):
		self.assertFalse(result["success"])
		self.assertIn(text, result["response"])
		self.assertEqual(self.finish.call_args.args, ("RUN-1", "Failed"))
		self.assertIn(text, self.finish.call_args.kwargs["error_message"])
		self.broker.enqueue.assert_not_called()
		for source in (self.prompt, self.skills, self.sources):
			source.assert_not_called()


class TestAgentSwitch(GateCase):
	def test_on_sends_instructions_skills_and_knowledge(self):
		self.assertTrue(self.run_turn()["success"])
		self.assertEqual(self.request().instructions, "be brief\n\nskill text")
		self.assertEqual(self.request().knowledge, "facts")

	def test_off_or_missing_refuses_the_run_and_sends_nothing(self):
		for value in (0, None):
			with self.subTest(value=value):
				self.saved = _saved_agent(allow_connected_computers=value)
				self.assert_refused(self.run_turn(), NOT_ENABLED)

	def test_an_unsaved_edit_cannot_turn_it_on(self):
		self.saved = _saved_agent(allow_connected_computers=0)
		draft = frappe._dict(name="AGENT", agent_name="AGENT", model="MODEL", allow_connected_computers=1)
		self.assert_refused(self.run_turn(agent_doc=draft), NOT_ENABLED)

	def test_knowledge_alone_is_refused_too(self):
		self.saved = _saved_agent(allow_connected_computers=0)
		with self.assertRaises(brain_context.ContextRefused):
			brain_context.build_knowledge(frappe._dict(name="AGENT"), "hello")
		self.sources.assert_not_called()


class TestRunOwnerAccess(GateCase):
	def test_owner_without_access_is_refused(self):
		self.saved = _saved_agent(allow_all_users=0)
		self.assert_refused(self.run_turn(), "You do not have access to this agent")

	def test_access_of_the_run_owner_counts_not_of_the_worker(self):
		frappe.session.user = ADMIN
		self.saved = _saved_agent(allow_all_users=0)
		self.assert_refused(self.run_turn(), "You do not have access to this agent")
		self.assertEqual([c.args[0] for c in self.set_user.call_args_list], [OWNER, ADMIN])

	def test_a_listed_user_is_allowed(self):
		self.saved = _saved_agent(allow_all_users=0, allowed_users=[SimpleNamespace(user=OWNER)])
		self.assertTrue(self.run_turn()["success"])

	def test_access_is_checked_before_the_switch_is_revealed(self):
		self.saved = _saved_agent(allow_all_users=0, allow_connected_computers=0)
		self.assert_refused(self.run_turn(), "You do not have access to this agent")


class TestConnectorVersion(unittest.TestCase):
	def test_version_is_stored_on_connect_and_shown_in_the_status(self):
		context = RequestContext(user=OWNER, auth_mode=AuthMode.API_KEY, credential_scopes=["brains:connect"])
		form = {"brain": "claude", "auth_method": "claude.ai", "cli_version": "2.0 (Claude)", "connector_version": "0.1.0"}
		with (
			mock.patch.object(endpoints.frappe, "local", SimpleNamespace(form_dict=form)),
			mock.patch.object(endpoints, "broker", mock.Mock(ONLINE="online", MAX_CLAIM_WAIT_SECONDS=20)) as broker,
		):
			broker.connect.return_value = "c1"
			endpoints.handle_connect(context)
			record = broker.connect.call_args.args[1]
			broker.presence.return_value = {**record, "state": "online"}
			status = endpoints.handle_status(context)
		self.assertEqual((status["connector_version"], status["cli_version"]), ("0.1.0", "2.0 (Claude)"))


if __name__ == "__main__":
	unittest.main()
