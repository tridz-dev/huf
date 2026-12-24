# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Site tests for the agent tools of the MCP endpoint (``huf_mcp_agent_tools``).

Runs go through the real v1 handlers and the real queue drainer; only the model call and the enqueue
are replaced. ``HUF_TEST_SITE=<site> python -m pytest huf/ai/external/tests/test_agent_tools.py``
"""

import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.external import audit, dispatch
from huf.ai.external.agents import tools as agent_tools
from huf.api.v1.context import AuthMode, RequestContext

USER = "mcp-agents-a@example.com"
OTHER = "mcp-agents-b@example.com"
ADMIN = "mcp-agents-sm@example.com"
AGENT = "mcp-agents-open"
SECOND = "mcp-agents-second"
CLOSED = "mcp-agents-closed"
NO_CHAT = "mcp-agents-no-chat"
AGENTS = (AGENT, SECOND, CLOSED, NO_CHAT)
PROVIDER = "mcp-agents-provider"
MODEL = "mcp-agents-model"
SCOPES = ["mcp:read", "agents:read", "agents:run", "conversations:read"]
NAMES = {"huf_agent_list", "huf_agent_run", "huf_run_get", "huf_guide"}
ENQUEUE = "huf.ai.agent.integration.enqueue_job"


def _uid(email):
	"""The User's name, which newer Frappe versions no longer set to the email address."""
	return frappe.db.get_value("User", {"email": email}, "name")


def _purge():
	frappe.set_user("Administrator")
	for doctype in ("Agent Message", "Agent Run", "Agent Conversation"):
		frappe.db.delete(doctype, {"agent": ("in", AGENTS)})
	frappe.cache.delete_keys("huf:mcp-cap:")
	frappe.cache.delete_keys("huf:mcp-agents:")


def _drop_fixtures():
	frappe.db.commit()  # a fresh snapshot: deleting a user touches rows other sessions may have changed
	_purge()
	for name in AGENTS:
		frappe.delete_doc("Agent", name, force=True, ignore_permissions=True, ignore_missing=True)
	for model in frappe.get_all("AI Model", {"provider": PROVIDER}, pluck="name"):
		frappe.delete_doc("AI Model", model, force=True, ignore_permissions=True)
	frappe.delete_doc("AI Provider", PROVIDER, force=True, ignore_permissions=True, ignore_missing=True)
	for user in filter(_uid, (USER, OTHER, ADMIN)):
		frappe.delete_doc("User", _uid(user), force=True, ignore_permissions=True, ignore_missing=True)
	frappe.db.commit()


class AgentToolsCase(IntegrationTestCase):
	"""Users, agents and helpers shared with ``test_mcp_streaming``."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_drop_fixtures()

		def make(doctype, **fields):
			return frappe.get_doc({"doctype": doctype, **fields}).insert(ignore_permissions=True)

		make("AI Provider", provider_name=PROVIDER, provider_brand="openai", api_key="sk-test")
		cls.model = make("AI Model", provider=PROVIDER, model_name=MODEL).name
		for name in AGENTS:
			make(
				"Agent",
				agent_name=name,
				description=f"about {name}",
				agent_modality="Text",
				provider=PROVIDER,
				model=cls.model,
				instructions="test",
				persist_conversation=1,
				allow_chat=int(name != NO_CHAT),
				allow_all_users=int(name != CLOSED),
			)
		for user, role in ((USER, "Huf User"), (OTHER, "Huf User"), (ADMIN, "System Manager")):
			make("User", email=user, first_name="mcp", send_welcome_email=0, roles=[{"role": role}])
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		_drop_fixtures()
		super().tearDownClass()

	def setUp(self):
		_purge()
		self._start(patch.dict(frappe.conf, {agent_tools.FLAG: 1, "huf_mcp_published_capabilities": 0}))
		self.enqueue = self._start(patch(ENQUEUE))
		self.addCleanup(_purge)

	def _start(self, patcher):
		value = patcher.start()
		self.addCleanup(patcher.stop)
		return value

	def _rpc(self, method, params=None, user=USER, scopes=SCOPES, agents=None):
		uid = _uid(user)
		context = RequestContext(
			user=uid,
			auth_mode=AuthMode.API_KEY,
			credential_id=f"key-{user}",
			credential_scopes=scopes,
			credential_agent_restriction=agents,
		)
		message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
		frappe.set_user(uid)
		try:
			with patch.object(dispatch, "_read_body", return_value=(message, None)):
				return dispatch.handle_mcp_request(context)
		finally:
			frappe.set_user("Administrator")

	def _call(self, tool, args=None, **kw):
		reply = self._rpc("tools/call", {"name": tool, "arguments": args or {}}, **kw)
		self.assertNotIn("error", reply)
		return reply["result"]

	def _ok(self, tool, args=None, **kw):
		result = self._call(tool, args, **kw)
		self.assertFalse(result["isError"], result)
		return result["structuredContent"]

	def _code(self, tool, args=None, **kw):
		result = self._call(tool, args, **kw)
		self.assertTrue(result["isError"], result)
		return result["structuredContent"]["error"]["code"]

	def _run(self, **kw):
		return self._ok("huf_agent_run", {"agent": AGENT, "input": "hello"}, **kw)

	def _drain(self, conversation_id, **mock):
		"""What the queue worker does, with the model call replaced."""
		from huf.ai.agent.integration import _run_queued_agent

		with patch("huf.ai.run.RunProvider.run", new=AsyncMock(**mock)):
			_run_queued_agent(conversation_id=conversation_id)


class TestAgentTools(AgentToolsCase):
	# ------------------------------------------------------------ flag
	def test_flag_off_hides_and_refuses(self):
		for published in (0, 1):
			conf = {agent_tools.FLAG: 0, "huf_mcp_published_capabilities": published}
			with self.subTest(published=published), patch.dict(frappe.conf, conf):
				listed = self._rpc("tools/list")
				names = {t["name"] for t in listed.get("result", {}).get("tools", [])}
				self.assertEqual(names, {"huf_discover", "huf_invoke"} if published else set())
				for name in NAMES:
					reply = self._rpc("tools/call", {"name": name, "arguments": {}})
					self.assertIn("error", reply)
					self.assertNotIn("result", reply)
		with patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 1}):
			frappe.conf.pop(agent_tools.FLAG)  # never set: off
			self.assertFalse(agent_tools.enabled())
			self.assertNotIn("instructions", self._rpc("initialize")["result"])

	def test_flag_on_lists_only_the_groups_that_are_on(self):
		self.assertEqual({t["name"] for t in self._rpc("tools/list")["result"]["tools"]}, NAMES)
		self.assertIn("error", self._rpc("tools/call", {"name": "huf_invoke", "arguments": {}}))
		with patch.dict(frappe.conf, {"huf_mcp_published_capabilities": 1}):
			names = {t["name"] for t in self._rpc("tools/list")["result"]["tools"]}
		self.assertEqual(names, NAMES | {"huf_discover", "huf_invoke"})
		init = self._rpc("initialize")["result"]
		self.assertIn("huf_agent_run", init["instructions"])
		self.assertIn("tools", init["capabilities"])

	# ------------------------------------------------------------ scopes
	def test_missing_scope_is_refused(self):
		cases = {
			"huf_agent_list": ({}, "agents:read"),
			"huf_agent_run": ({"agent": AGENT, "input": "x"}, "agents:run"),
			"huf_run_get": ({"run_id": "x"}, "conversations:read"),
		}
		for tool, (args, scope) in cases.items():
			with self.subTest(tool=tool), patch.object(audit, "emit", wraps=audit.emit) as emit:
				code = self._code(tool, args, scopes=[s for s in SCOPES if s != scope])
				self.assertEqual(code, "scope_missing")
				self.assertEqual(emit.call_args.args[0], "deny")
		self.assertIn("error", self._rpc("tools/call", {"name": "huf_guide"}, scopes=["agents:read"]))
		self.assertEqual(frappe.db.count("Agent Run", {"agent": AGENT}), 0)

	# ------------------------------------------------------------ list and access
	def test_list_shows_only_runnable_agents(self):
		def ids(**kw):
			agents = self._ok("huf_agent_list", {"query": "mcp-agents"}, **kw)["agents"]
			return {a["id"] for a in agents}

		self.assertEqual(ids(), {AGENT, SECOND})
		self.assertEqual(ids(user=ADMIN), {AGENT, SECOND, CLOSED})
		self.assertEqual(ids(agents={"mode": "selected", "agents": [SECOND]}), {SECOND})
		found = self._ok("huf_agent_list", {"query": "ABOUT open"})["agents"]
		self.assertEqual([a["id"] for a in found], [AGENT])
		self.assertEqual(set(found[0]), {"id", "name", "description"})

	def test_list_and_run_follow_the_agents_users_and_roles(self):
		def close():
			frappe.db.delete("Agent User", {"parent": CLOSED})
			frappe.db.delete("Agent Role", {"parent": CLOSED})
			frappe.clear_document_cache("Agent", CLOSED)
			frappe.db.commit()  # runs commit the rows below, so removing them must be committed too

		self.addCleanup(close)
		cases = ({"allowed_users": [{"user": _uid(OTHER)}]}, {"allowed_roles": [{"role": "Huf User"}]})
		for rows, visible in zip(cases, ({OTHER}, {USER, OTHER}), strict=True):
			doc = frappe.get_doc("Agent", CLOSED)
			doc.update({"allowed_users": [], "allowed_roles": [], **rows})
			doc.save(ignore_permissions=True)
			for user in (USER, OTHER):
				with self.subTest(rows=rows, user=user):
					listed = self._ok("huf_agent_list", {"query": CLOSED}, user=user)["agents"]
					self.assertEqual(bool(listed), user in visible)
					ran = self._call("huf_agent_run", {"agent": CLOSED, "input": "x"}, user=user)
					self.assertEqual(ran["isError"], user not in visible)

	def test_run_refuses_agents_the_caller_may_not_use(self):
		def code(agent, **kw):
			return self._code("huf_agent_run", {"agent": agent, "input": "x"}, **kw)

		self.assertEqual(code("mcp-agents-missing"), "not_found")
		self.assertEqual(code(CLOSED), "not_found")
		self.assertEqual(code(NO_CHAT), "agent_unavailable")
		self.assertEqual(code(AGENT, agents={"mode": "selected", "agents": [SECOND]}), "not_found")
		self.assertEqual(frappe.db.count("Agent Run", {"agent": ("in", AGENTS)}), 0)

	# ------------------------------------------------------------ run and read
	def test_queued_run_then_completed_with_output(self):
		started = self._run()
		self.assertEqual(started["status"], "queued")
		self.assertIsNone(started["output"])
		self.enqueue.assert_called_once()
		waiting = self._ok("huf_run_get", {"run_id": started["run_id"]})
		self.assertEqual((waiting["status"], waiting["output"]), ("queued", None))

		result = SimpleNamespace(final_output="the answer", new_items=[], usage={}, cost=0)
		self._drain(started["conversation_id"], return_value=result)
		done = self._ok("huf_run_get", {"run_id": started["run_id"], "wait_seconds": 10})
		self.assertEqual((done["status"], done["output"]), ("completed", "the answer"))
		self.assertEqual((done["agent"], done["conversation_id"]), (AGENT, started["conversation_id"]))

	def test_failed_run_hides_the_raw_error(self):
		started = self._run()
		self._drain(started["conversation_id"], side_effect=RuntimeError("secret-detail"))
		done = self._ok("huf_run_get", {"run_id": started["run_id"]})
		self.assertEqual((done["status"], done["error"]["code"]), ("failed", "agent_failed"))
		self.assertNotIn("secret-detail", json.dumps(done))

	def test_wait_sees_a_change_committed_by_another_connection(self):
		run_id = self._run()["run_id"]
		site, sites_path = frappe.local.site, frappe.local.sites_path

		def finish():
			time.sleep(1)
			frappe.init(site, sites_path=sites_path)
			frappe.connect()
			frappe.db.set_value("Agent Run", run_id, {"status": "Success", "response": "late"})
			frappe.db.commit()
			frappe.destroy()

		worker = threading.Thread(target=finish)
		begin = time.monotonic()
		worker.start()
		done = self._ok("huf_run_get", {"run_id": run_id, "wait_seconds": 10})
		worker.join()
		self.assertEqual((done["status"], done["output"]), ("completed", "late"))
		self.assertLess(time.monotonic() - begin, 8)

	def test_wait_is_bounded_and_one_at_a_time(self):
		run_id = self._run()["run_id"]
		for bad in (-1, 11, "5"):
			self.assertEqual(
				self._code("huf_run_get", {"run_id": run_id, "wait_seconds": bad}), "invalid_arguments"
			)
		begin = time.monotonic()
		self.assertEqual(self._ok("huf_run_get", {"run_id": run_id, "wait_seconds": 1})["status"], "queued")
		self.assertGreaterEqual(time.monotonic() - begin, 1)
		frappe.cache.set(frappe.cache.make_key(f"huf:mcp-agents:wait:{_uid(USER)}:key-{USER}"), "1", ex=20)
		begin = time.monotonic()
		self._ok("huf_run_get", {"run_id": run_id, "wait_seconds": 10})
		self.assertLess(time.monotonic() - begin, 5)

	# ------------------------------------------------------------ ownership
	def test_another_users_run_is_refused(self):
		run_id = self._run()["run_id"]
		for user in (OTHER, ADMIN):  # a System Manager gets no pass here
			with self.subTest(user=user):
				self.assertEqual(self._code("huf_run_get", {"run_id": run_id}, user=user), "not_found")
		self.assertEqual(self._code("huf_run_get", {"run_id": "missing"}), "not_found")
		other_agent = {"mode": "selected", "agents": [SECOND]}
		self.assertEqual(self._code("huf_run_get", {"run_id": run_id}, agents=other_agent), "not_found")

	def test_conversation_is_continued_only_by_its_owner_and_agent(self):
		conversation = self._run()["conversation_id"]
		args = {"agent": AGENT, "input": "more", "conversation_id": conversation}
		again = self._ok("huf_agent_run", args)
		self.assertEqual(again["conversation_id"], conversation)
		self.assertEqual(frappe.db.count("Agent Run", {"conversation": conversation}), 2)

		for user in (OTHER, ADMIN):
			self.assertEqual(self._code("huf_agent_run", args, user=user), "not_found")
		self.assertEqual(self._code("huf_agent_run", {**args, "agent": SECOND}), "not_found")
		frappe.db.set_value("Agent Conversation", conversation, "is_active", 0)
		self.assertEqual(self._code("huf_agent_run", args), "conversation_closed")
		self.assertEqual(frappe.db.count("Agent Run", {"agent": ("in", AGENTS)}), 2)

	# ------------------------------------------------------------ limits
	def test_three_active_runs_per_user(self):
		with patch.dict(frappe.conf):
			frappe.conf.pop("huf_mcp_max_active_agent_runs_per_user", None)
			runs = [self._run()["run_id"] for _ in range(3)]
			args = {"agent": AGENT, "input": "x"}
			self.assertEqual(self._code("huf_agent_run", args), "too_many_active_runs")
			self.assertEqual(frappe.db.count("Agent Run", {"agent": AGENT}), 3)
			self._run(user=OTHER)  # the limit is per user
			frappe.db.set_value("Agent Run", runs[0], "status", "Success")
			self._run()

	def test_failed_start_gives_the_slot_back_and_leaves_nothing(self):
		target = "huf.ai.chat_api.run_agent_sync"
		with patch(target, side_effect=RuntimeError("secret-detail")), patch.object(frappe, "log_error"):
			for _ in range(4):
				result = self._call("huf_agent_run", {"agent": AGENT, "input": "x"})
				self.assertEqual(result["structuredContent"]["error"]["code"], "execution_failed")
				self.assertNotIn("secret-detail", json.dumps(result))
		self.assertEqual(frappe.db.count("Agent Conversation", {"agent": AGENT}), 0)
		self._run()

	# ------------------------------------------------------------ guide
	def test_guide(self):
		text = self._call("huf_guide")["content"][0]["text"]
		for name in NAMES - {"huf_guide"}:
			self.assertIn(name, text)
		self.assertIn(str(agent_tools.MAX_INPUT_CHARS), text)
		for topic in agent_tools.GUIDE_TOPICS:
			part = self._call("huf_guide", {"topic": topic})["content"][0]["text"]
			self.assertTrue(part.startswith(f"## {topic}\n"))
			self.assertIn(part, text)
		self.assertEqual(self._code("huf_guide", {"topic": "nope"}), "invalid_arguments")
