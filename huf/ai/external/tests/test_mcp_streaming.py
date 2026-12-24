# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Site tests for the SSE replies of the MCP endpoint (``huf_agent_run`` and ``huf_run_get``).

``HUF_TEST_SITE=<site> python -m pytest huf/ai/external/tests/test_mcp_streaming.py``
"""

import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response

from huf.ai.external import dispatch
from huf.ai.external.agents import tools as agent_tools
from huf.ai.external.tests import test_agent_tools as base
from huf.api.v1.context import AuthMode, RequestContext

SSE = "application/json, text/event-stream"  # what MCP clients send
NO_READ = ["mcp:read", "agents:run"]


class TestMcpStreaming(base.AgentToolsCase):
	def _post(self, tool, args, accept=SSE, progress=None, user=base.USER, scopes=base.SCOPES):
		"""The raw reply of the route handler, with the caller's user restored as the router does."""
		params = {"name": tool, "arguments": args}
		if progress is not None:
			params["_meta"] = {"progressToken": progress}
		body = {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": params}
		headers = {} if accept is None else {"Accept": accept}
		request = Request(EnvironBuilder(method="POST", json=body, headers=headers).get_environ())
		uid = base._uid(user)
		context = RequestContext(
			user=uid, auth_mode=AuthMode.API_KEY, credential_id=f"key-{user}", credential_scopes=scopes
		)
		frappe.set_user(uid)
		try:
			with patch.object(frappe.local, "request", request, create=True):
				return dispatch.handle_mcp_request(context)
		finally:
			frappe.set_user("Administrator")

	def _events(self, response):
		"""Read the whole stream as JSON-RPC messages."""
		self.assertIsInstance(response, Response)
		self.assertEqual(response.mimetype, "text/event-stream")
		events = []
		for block in response.get_data(as_text=True).strip().split("\n\n"):
			event, data = block.split("\n")
			self.assertEqual(event, "event: message")
			events.append(json.loads(data.removeprefix("data: ")))
		self.assertEqual(frappe.session.user, "Administrator")
		return events

	def _answer(self, message):
		self.assertEqual((message["jsonrpc"], message["id"]), ("2.0", 7))
		return message["result"]["structuredContent"]

	def _queued(self):
		return self._post("huf_agent_run", {"agent": base.AGENT, "input": "hello"}, accept=None)["result"][
			"structuredContent"
		]

	def _set_statuses(self, run_id, *steps):
		"""Commit each step from another connection, one second apart, as a queue worker does."""
		site, sites_path = frappe.local.site, frappe.local.sites_path

		def work():
			frappe.init(site, sites_path=sites_path)
			frappe.connect()
			for values in steps:
				time.sleep(1)
				frappe.db.set_value("Agent Run", run_id, values)
				frappe.db.commit()
			frappe.destroy()

		worker = threading.Thread(target=work)
		worker.start()
		self.addCleanup(worker.join)

	def _slot(self):
		return frappe.cache.make_key(f"huf:mcp-agents:wait:{base._uid(base.USER)}:key-{base.USER}")

	def _waiting(self):
		return bool(frappe.cache.get(self._slot()))  # not exists(), which would prefix the key again

	def test_completed_run_is_one_final_event(self):
		run = self._queued()
		result = SimpleNamespace(final_output="line one\n\nline two", new_items=[], usage={}, cost=0)
		self._drain(run["conversation_id"], return_value=result)
		args = {"run_id": run["run_id"], "wait_seconds": 10}
		events = self._events(self._post("huf_run_get", args, progress="t"))
		self.assertEqual(len(events), 1)
		done = self._answer(events[0])
		self.assertEqual((done["status"], done["output"]), ("completed", "line one\n\nline two"))
		plain = self._post("huf_run_get", args, accept=None)
		self.assertEqual(events[0], plain)

	def test_progress_comes_before_the_final_event(self):
		run_id = self._queued()["run_id"]
		self._set_statuses(run_id, {"status": "Started"}, {"status": "Success", "response": "late"})
		args = {"run_id": run_id, "wait_seconds": 10}
		*progress, final = self._events(self._post("huf_run_get", args, progress="tok-1"))
		self.assertEqual({p["method"] for p in progress}, {"notifications/progress"})
		self.assertTrue(all("id" not in p for p in progress))
		self.assertEqual(
			[(p["params"]["progressToken"], p["params"]["progress"]) for p in progress],
			[("tok-1", 1), ("tok-1", 2)],
		)
		self.assertEqual([p["params"]["message"].split()[-1] for p in progress], ["queued", "running"])
		done = self._answer(final)
		self.assertEqual((done["status"], done["output"], done["agent"]), ("completed", "late", base.AGENT))
		self.assertFalse(self._waiting())

	def test_agent_run_streams_its_own_answer(self):
		response = self._post("huf_agent_run", {"agent": base.AGENT, "input": "hello"}, progress=0)
		# The run exists before the body is read.
		run_id = frappe.db.get_value("Agent Run", {"agent": base.AGENT}, "name")
		self._set_statuses(run_id, {"status": "Success", "response": "the answer"})
		progress, final = self._events(response)
		self.assertEqual(progress["params"]["progressToken"], 0)
		done = self._answer(final)
		self.assertEqual(
			(done["run_id"], done["status"], done["output"]), (run_id, "completed", "the answer")
		)

	def test_no_progress_without_a_token(self):
		args = {"run_id": self._queued()["run_id"], "wait_seconds": 1}
		for token in (None, True, {"a": 1}):
			with self.subTest(token=token):
				events = self._events(self._post("huf_run_get", args, progress=token))
				self.assertEqual([self._answer(e)["status"] for e in events], ["queued"])

	def test_without_the_accept_header_the_reply_is_json(self):
		# No Accept value is refused, now or before: one that does not name SSE gets the JSON body.
		for accept in (None, "application/json", "*/*", "text/html", "not a media type"):
			with self.subTest(accept=accept):
				base._purge()
				begin = time.monotonic()
				run = self._post("huf_agent_run", {"agent": base.AGENT, "input": "x"}, accept, progress="t")
				self.assertIsInstance(run, dict)
				self.assertEqual(self._answer(run)["status"], "queued")
				read = self._post(
					"huf_run_get", {"run_id": self._answer(run)["run_id"]}, accept, progress="t"
				)
				self.assertIsInstance(read, dict)
				self.assertEqual(self._answer(read)["status"], "queued")
				self.assertLess(time.monotonic() - begin, 5)

	def test_other_tools_stay_json(self):
		for tool in ("huf_guide", "huf_agent_list"):
			self.assertIsInstance(self._post(tool, {}), dict)
		self.assertIn("error", self._post("huf_unknown", {}))
		with patch.dict(frappe.conf, {agent_tools.FLAG: 0, "huf_mcp_published_capabilities": 1}):
			self.assertIn("error", self._post("huf_run_get", {"run_id": "x"}))

	def test_refusals_are_the_final_event(self):
		run_id = self._queued()["run_id"]
		cases = (
			("not_found", {"run_id": run_id, "wait_seconds": 10}, {"user": base.OTHER}),
			("not_found", {"run_id": run_id, "wait_seconds": 10}, {"user": base.ADMIN}),
			("scope_missing", {"run_id": run_id}, {"scopes": NO_READ}),
			("invalid_arguments", {"run_id": run_id, "wait_seconds": 11}, {}),
		)
		for code, args, kw in cases:
			with self.subTest(code=code, **kw):
				events = self._events(self._post("huf_run_get", args, progress="t", **kw))
				self.assertEqual(len(events), 1)
				self.assertTrue(events[0]["result"]["isError"])
				self.assertEqual(self._answer(events[0])["error"]["code"], code)

	def test_waiting_limits_hold(self):
		run_id = self._queued()["run_id"]
		begin = time.monotonic()
		self._events(self._post("huf_run_get", {"run_id": run_id}))  # no wait_seconds: no wait
		self._events(self._post("huf_agent_run", {"agent": base.AGENT, "input": "x"}, scopes=NO_READ))
		frappe.cache.set(self._slot(), "1", ex=30)  # another call of this credential is waiting
		self._events(self._post("huf_run_get", {"run_id": run_id, "wait_seconds": 10}))
		self._events(self._post("huf_agent_run", {"agent": base.AGENT, "input": "x"}))
		self.assertLess(time.monotonic() - begin, 8)
		self.assertTrue(self._waiting())

	def test_a_client_that_disconnects_frees_the_waiting_slot(self):
		run_id = self._queued()["run_id"]
		self._set_statuses(run_id, {"status": "Started"})
		response = self._post("huf_run_get", {"run_id": run_id, "wait_seconds": 10}, progress="t")
		body = iter(response.response)
		next(body)
		next(body)  # the second status arrives while the call is waiting
		self.assertTrue(self._waiting())
		response.close()
		self.assertFalse(self._waiting())
		self.assertEqual(frappe.session.user, "Administrator")

	def test_a_run_that_disappears_still_ends_the_stream(self):
		run_id = self._queued()["run_id"]
		response = self._post("huf_run_get", {"run_id": run_id, "wait_seconds": 10}, progress="t")
		frappe.db.delete("Agent Run", {"name": run_id})
		final = self._answer(self._events(response)[-1])
		self.assertEqual((final["run_id"], final["status"]), (run_id, "queued"))
