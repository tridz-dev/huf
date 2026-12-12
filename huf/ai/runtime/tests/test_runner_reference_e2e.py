"""Reference HUF Runner (T01-PR9) driven against the real runner API on a bench.

The reference runner (``scripts/huf_runner``) speaks to the server only through its signed
client; here the transport dispatches in-process to ``huf.ai.runtime.dispatcher`` after verifying
the HMAC with ``runners.authenticate`` (the same check the whitelisted endpoints do), so the
runner's request signing and payloads are exercised for real. Model turns go through the HUF model
proxy (``model_completion`` / ``model_stream``); only the final provider call is replaced by a script,
so the proxy's lease, budget and accounting checks run for real. Needs a bench.
"""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.runtime import dispatcher as dp
from huf.ai.runtime import runners as rn
from huf.ai.runtime.dispatcher import model_call
from huf.ai.runtime.tests import test_runner_protocol as base

_SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"
if str(_SCRIPTS) not in sys.path:
	sys.path.insert(0, str(_SCRIPTS))

from huf_runner import client as rc
from huf_runner.loop import JobContext, RunLoop

PROVIDER_KEY = "zz-e2e-provider-key-0123456789"

_ROUTES = {
	"claim_job": lambda ctx, p: dp.claim_job(ctx, p.get("max_jobs", 1), 0),
	"renew_lease": lambda ctx, p: dp.renew_lease(ctx, p["run_id"], p["lease_token"]),
	"lease_state": lambda ctx, p: dp.lease_state(ctx, p["run_id"], p["lease_token"]),
	"post_events": lambda ctx, p: dp.post_events(
		ctx, p["run_id"], p["lease_token"], p["events"], p["idempotency_key"]
	),
	"request_tool": lambda ctx, p: dp.request_tool(ctx, p["run_id"], p["lease_token"], p["call"]),
	"checkpoint": lambda ctx, p: dp.checkpoint(ctx, p["run_id"], p["lease_token"], p["state_blob_ref"]),
	"lease_credential": lambda ctx, p: dp.lease_credential(ctx, p["run_id"], p["lease_token"]),
	"model_completion": lambda ctx, p: dp.model_completion(ctx, p["run_id"], p["lease_token"], p["request"]),
	"complete": lambda ctx, p: dp.complete(ctx, p["run_id"], p["lease_token"], p["result"], p.get("usage")),
}


def _authenticate(method, path, headers, body):
	try:
		rn.authenticate(
			headers.get(rn.HEADER_TOKEN),
			headers.get(rn.HEADER_TS),
			headers.get(rn.HEADER_NONCE),
			headers.get(rn.HEADER_SIG),
			method,
			path,
			body,
		)
	except frappe.AuthenticationError as e:
		return 401, json.dumps({"exception": str(e)})
	return None


def _stream_transport(method, path, headers, body):
	"""``model_stream``: same checks as any request, then the SSE body as text lines."""
	denied = _authenticate(method, path, headers, body)
	if denied:
		return denied[0], iter([denied[1]])
	p = json.loads(body)
	try:
		resp = dp.model_stream(_transport.ctx, p["run_id"], p["lease_token"], p["request"])
	except dp.LeaseFenced as e:
		return 409, iter([json.dumps({"exception": str(e)})])
	except frappe.PermissionError as e:
		return 403, iter([json.dumps({"exception": str(e)})])
	except frappe.ValidationError as e:
		return 422, iter([json.dumps({"exception": str(e)})])
	text = b"".join(resp.response).decode()
	return 200, iter(text.splitlines())


def _transport(method, path, headers, body):
	"""Server side of one request: verify the signature, route, map errors like HTTP would."""
	denied = _authenticate(method, path, headers, body)
	if denied:
		return denied
	ctx = _transport.ctx
	name = path.rsplit(".", 1)[-1]
	try:
		out = _ROUTES[name](ctx, json.loads(body or b"{}"))
	except dp.LeaseFenced as e:
		return 409, json.dumps({"exception": str(e)})
	except frappe.PermissionError as e:
		return 403, json.dumps({"exception": str(e)})
	except frappe.ValidationError as e:
		return 422, json.dumps({"exception": str(e)})
	return 200, json.dumps({"message": out}, default=str)


class _Provider:
	"""Scripted stand-in for the provider call behind the proxy; records the key HUF used."""

	def __init__(self, *replies):
		self.queue = list(replies)
		self.keys = []

	def _next(self, kwargs):
		self.keys.append(kwargs.get("api_key"))
		item = self.queue.pop(0)
		return item(kwargs) if callable(item) else item

	def completion(self, **kwargs):
		r = self._next(kwargs)
		calls = [
			SimpleNamespace(id=c["id"], function=SimpleNamespace(name=c["name"], arguments=c["arguments"]))
			for c in r["tool_calls"]
		] or None
		return SimpleNamespace(
			choices=[
				SimpleNamespace(
					finish_reason="stop", message=SimpleNamespace(content=r["content"], tool_calls=calls)
				)
			],
			usage=_usage(r),
		)

	def stream(self, **kwargs):
		r = self._next(kwargs)
		chunks = []
		if r["content"]:
			chunks.append({"choices": [{"delta": {"content": r["content"]}}]})
		for i, c in enumerate(r["tool_calls"]):
			fn = {"name": c["name"], "arguments": c["arguments"]}
			chunks.append(
				{"choices": [{"delta": {"tool_calls": [{"index": i, "id": c["id"], "function": fn}]}}]}
			)
		chunks.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
		chunks.append({"choices": [], "usage": _usage(r)})
		return iter(chunks)


def _usage(r):
	u = r["usage"]
	return {
		"prompt_tokens": u["input_tokens"],
		"completion_tokens": u["output_tokens"],
		"prompt_tokens_details": {"cached_tokens": u["cached_tokens"]},
	}


def _reply(content="", calls=None, i=100, o=20, c=0):
	return {
		"content": content,
		"tool_calls": calls or [],
		"usage": {"input_tokens": i, "output_tokens": o, "cached_tokens": c},
	}


def _call(cid, name="t01pr8_echo", x=1):
	return {"id": cid, "name": name, "arguments": f'{{"x": {x}}}'}


class TestReferenceRunnerE2E(unittest.TestCase):
	def setUp(self):
		self.fx = base.TestRunnerProtocolIntegration("test_e2e_events_tool_approval_complete")
		self.fx.setUp()
		self.addCleanup(self.fx.tearDown)
		self.out = rn.create_runner(f"ref-{frappe.generate_hash(length=6)}", self.fx.pool)
		frappe.db.set_value("Runner", self.out["runner"], "status", "Online")
		_transport.ctx = rn.AuthContext(self.out["runner"], self.fx.pool, self.out["token_id"])
		self.token = self.out["token"]  # "<token_id>.<secret>", shown once
		self._watch_credential_leases()
		self.client = rc.HufClient(
			"https://huf.test", self.token, transport=_transport, stream_transport=_stream_transport
		)
		# the proxy calls the provider with HUF's own key (the fixture provider has none)
		provider = frappe.db.get_value("Agent", self.fx.agent, "provider")
		doc = frappe.get_doc("AI Provider", provider)
		self._orig_key = doc.get_password("api_key", raise_exception=False)
		# Saving a keyed provider re-provisions the Hub Orchestrator onto it (on_ai_provider_update); put the
		# agent back afterwards so it is not left pointing at the fixture model deleted in tearDown.
		self._snapshot_hub_orchestrator()
		doc.api_key = PROVIDER_KEY
		doc.save(ignore_permissions=True)
		self.addCleanup(self._restore_key, provider)
		# The pool does not allow the raw key lease (the default): the proxy is the only model path.
		self.assertFalse(frappe.db.get_value("Runtime Pool", self.fx.pool, "allow_raw_provider_key_lease"))

	def _snapshot_hub_orchestrator(self):
		from huf.ai.app_seeding.hub_orchestrator import HUB_AGENT_NAME

		fields = ("provider", "model", "disabled")
		before = frappe.db.get_value("Agent", HUB_AGENT_NAME, fields, as_dict=True)
		if not before:
			return

		def restore():
			if frappe.db.exists("Agent", HUB_AGENT_NAME):
				frappe.db.set_value("Agent", HUB_AGENT_NAME, dict(before), update_modified=False)
				frappe.db.commit()

		self.addCleanup(restore)

	def _restore_key(self, provider):
		if self._orig_key and frappe.db.exists("AI Provider", provider):
			doc = frappe.get_doc("AI Provider", provider)
			doc.api_key = self._orig_key
			doc.save(ignore_permissions=True)

	def _watch_credential_leases(self):
		self._lease_credential_calls = []
		real = _ROUTES["lease_credential"]

		def spy(ctx, p):
			self._lease_credential_calls.append(p["run_id"])
			return real(ctx, p)

		p = patch.dict(_ROUTES, {"lease_credential": spy})
		p.start()
		self.addCleanup(p.stop)

	def _claim(self, run):
		jobs = [j for j in self.client.claim_job(5, 0)["jobs"] if j["run_id"] == run]
		self.assertEqual(len(jobs), 1)
		job = jobs[0]
		# The manifest carries no prompt/instructions yet (plan gap, see docs/runner.md): inject them.
		job["manifest"]["manifest"].setdefault("context", {})["inline_messages"] = [
			{"role": "system", "content": "x"},
			{"role": "user", "content": "p"},
		]
		return job

	def _loop(self, job, provider, **kw):
		ctx = JobContext(job)
		kw.setdefault("poll_s", 0)
		kw.setdefault("sleep", lambda s: None)
		self._patch_provider(provider)
		return ctx, RunLoop(self.client, ctx, **kw)

	def _status(self, loop, run):
		"""Run the loop; on a failed run include HUF's recorded error in the assertion message."""
		status = loop.run()["status"]
		if status != "Success":
			status += f" ({frappe.db.get_value('Agent Run', run, 'error_message')})"
		return status

	def _patch_provider(self, provider):
		for name, fn in (
			("_provider_completion", provider.completion),
			("_provider_stream", provider.stream),
		):
			p = patch.object(model_call, name, side_effect=fn)
			p.start()
			self.addCleanup(p.stop)

	def test_tool_run_completes_with_usage_and_cost_matching_worker_path(self):
		from huf.ai.cost_calculator import calculate_cost

		run = self.fx._run()
		job = self._claim(run)
		llm = _Provider(_reply("", [_call("c1", x=7)], i=100, o=20), _reply("all done", i=150, o=30, c=10))
		_ctx, loop = self._loop(job, llm)
		self.assertEqual(self._status(loop, run), "Success")
		row = frappe.db.get_value(
			"Agent Run",
			run,
			["status", "response", "input_tokens", "output_tokens", "cached_tokens", "cost", "lease_owner"],
			as_dict=True,
		)
		self.assertEqual((row.status, row.response, row.lease_owner), ("Success", "all done", None))
		self.assertEqual((row.input_tokens, row.output_tokens, row.cached_tokens), (250, 50, 10))
		model = frappe.db.get_value("Agent", self.fx.agent, "model")
		self.assertAlmostEqual(row.cost or 0, calculate_cost(model, 250, 50, 10)[0] or 0, places=8)
		self.assertEqual(len(base.CALLS), 1)  # the python tool ran once, as the run owner
		self.assertEqual(base.CALLS[0]["user"], frappe.db.get_value("Agent Run", run, "owner"))
		self.assertEqual(len(llm.keys), 2)  # two model turns, each through the proxy
		self.assertEqual(set(llm.keys), {PROVIDER_KEY}, "HUF calls the provider with its own key")
		self.assertEqual(self._lease_credential_calls, [], "default runner must not lease the raw key")

	def test_streaming_run_completes_through_model_stream(self):
		run = self.fx._run()
		job = self._claim(run)
		llm = _Provider(_reply("", [_call("s1", x=2)], i=40, o=5), _reply("streamed answer", i=60, o=9))
		_ctx, loop = self._loop(job, llm, stream=True)
		self.assertEqual(self._status(loop, run), "Success")
		row = frappe.db.get_value(
			"Agent Run", run, ["status", "response", "input_tokens", "output_tokens"], as_dict=True
		)
		self.assertEqual((row.status, row.response), ("Success", "streamed answer"))
		self.assertEqual((row.input_tokens, row.output_tokens), (100, 14))
		self.assertEqual(len(base.CALLS), 1)
		self.assertEqual(self._lease_credential_calls, [])

	def test_runner_cannot_lease_raw_key_when_pool_does_not_allow_it(self):
		run = self.fx._run()
		job = self._claim(run)
		with self.assertRaises(rc.ApiError):
			self.client.lease_credential(run, job["lease_token"])

	def test_proxy_refuses_a_forged_lease_token(self):
		run = self.fx._run()
		self._claim(run)
		self._patch_provider(_Provider(_reply("never")))
		with self.assertRaises(rc.LeaseFenced):
			self.client.model_completion(
				run, "not-the-lease", {"messages": [{"role": "user", "content": "x"}]}
			)

	def test_approval_tool_waits_then_runs_after_decision(self):
		run = self.fx._run()
		job = self._claim(run)
		llm = _Provider(_reply("", [_call("a1", "t01pr8_confirm")]), _reply("approved path"))
		decided = []

		def sleep(_s):
			if not decided:
				dp.decide_tool_call(run, "a1", True)
				decided.append(1)

		_, loop = self._loop(job, llm, sleep=sleep)
		self.assertEqual(self._status(loop, run), "Success")
		self.assertEqual(len(base.CALLS), 1)

	def test_rejected_approval_is_fed_back_and_run_still_completes(self):
		run = self.fx._run()
		job = self._claim(run)
		llm = _Provider(_reply("", [_call("a1", "t01pr8_confirm")]), _reply("understood"))
		_, loop = self._loop(job, llm, sleep=lambda s: dp.decide_tool_call(run, "a1", False))
		self.assertEqual(self._status(loop, run), "Success")
		self.assertEqual(base.CALLS, [])

	def test_tool_not_attached_to_agent_is_denied_by_huf(self):
		run = self.fx._run()
		job = self._claim(run)
		# the model asks for a tool the manifest does not list: the runner refuses locally; and if the
		# manifest were tampered with, HUF still denies it (permissions re-checked per call)
		job["manifest"]["manifest"]["tools"].append({"name": "t01pr8_not_attached", "json_schema": {}})
		llm = _Provider(_reply("", [_call("n1", "t01pr8_not_attached")]), _reply("ok"))
		_, loop = self._loop(job, llm)
		loop.run()
		self.assertEqual(base.CALLS, [])

	def test_runner_killed_mid_run_requeues_without_duplicate_side_effect(self):
		from huf.ai.runtime import leases

		run = self.fx._run()
		job = self._claim(run)

		class Killed(BaseException):
			pass

		def dying(kwargs):
			if not any(m["role"] == "tool" for m in kwargs["messages"]):
				return _reply("", [_call("w1", x=3)])
			raise Killed

		dying_llm = _Provider(dying, dying)

		_, loop = self._loop(job, dying_llm)
		with self.assertRaises(Killed):
			loop.run()
		self.assertEqual(len(base.CALLS), 1)
		self.assertEqual(frappe.db.get_value("Agent Run", run, "status"), "Started")  # nothing completed
		dp.expire_lease_now(run)
		frappe.db.set_value("Agent Run", run, "max_attempts", 2)
		self.assertIn(run, leases.recover_expired()["requeued"])
		job2 = self._claim(run)
		self.assertEqual(job2["attempt"], 2)
		# a fresh runner replays the same deterministic call id: HUF returns the stored result
		llm = _Provider(_reply("", [_call("w1", x=3)]), _reply("recovered"))
		_, loop2 = self._loop(job2, llm)
		self.assertEqual(self._status(loop2, run), "Success")
		self.assertEqual(len(base.CALLS), 1, "duplicated tool side effect after restart")
		with self.assertRaises(rc.LeaseFenced):  # the dead attempt's token no longer acts
			self.client.post_events(run, job["lease_token"], [{"seq": 1, "type": "x"}], "z")

	def test_cancel_mid_run_completes_failed_and_stops_calling_model(self):
		from huf.ai.run_control import cancel_agent_run

		run = self.fx._run()
		job = self._claim(run)
		llm_calls = []

		def scripted(kwargs):
			llm_calls.append(1)
			cancel_agent_run(run)
			ctx.cancel.set() if self.client.lease_state(run, ctx.token)["cancel_requested"] else None
			return _reply("", [_call("c1")])

		llm = _Provider(scripted)

		ctx, loop = self._loop(job, llm)
		self.assertEqual(loop.run()["status"], "Failed")
		self.assertEqual(len(llm_calls), 1)
		self.assertEqual(base.CALLS, [])

	def test_bad_secret_and_replayed_request_rejected(self):
		bad = rc.HufClient("https://huf.test", f"{self.out['token_id']}.wrong", transport=_transport)
		with self.assertRaises(rc.AuthError):
			bad.claim_job(1, 0)
		path = rc.API_PREFIX + "claim_job"
		headers = rc.signed_headers(self.token, "POST", path, b"{}")
		first = _transport("POST", path, headers, b"{}")
		self.assertNotEqual(first[0], 401)
		self.assertEqual(_transport("POST", path, headers, b"{}")[0], 401)  # nonce replay

	def test_cross_run_lease_token_rejected_via_runner_client(self):
		run_a, run_b = self.fx._run(), self.fx._run()
		jobs = {j["run_id"]: j for j in self.client.claim_job(5, 0)["jobs"]}
		self.assertTrue({run_a, run_b} <= set(jobs))
		with self.assertRaises(rc.LeaseFenced):
			self.client.request_tool(
				run_b, jobs[run_a]["lease_token"], {"tool_name": "t01pr8_echo", "call_id": "x1", "args": {}}
			)
