"""Runner model proxy on a bench: auth, lease, pool, model, budget, streaming, accounting, no key leak.

The provider call itself is replaced by a fake (no network); everything else is real: signed
runner identity, claim, lease token, Agent Run accounting, cost_calculator custom pricing.
"""

import json
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.run_budget import RunBudgetExceeded
from huf.ai.runtime import dispatcher as dp
from huf.ai.runtime import runners as rn
from huf.ai.runtime.dispatcher import model_call
from huf.ai.runtime.tests import test_runner_protocol as _rp
from huf.ai.runtime.tests.test_runner_protocol import FakeRunner


SECRET = "zz-proxy-test-secret-0123456789"
REQ = {"messages": [{"role": "user", "content": "hi"}], "params": {"max_tokens": 50}}


def _fake_response(content="pong", usage=(1000, 500)):
	return SimpleNamespace(
		choices=[
			SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=content, tool_calls=None))
		],
		usage={"prompt_tokens": usage[0], "completion_tokens": usage[1]},
	)


class _LogCapture(logging.Handler):
	def __init__(self):
		super().__init__()
		self.lines = []

	def emit(self, record):
		self.lines.append(record.getMessage())


class TestModelProxyBench(unittest.TestCase):
	_pool = _rp.TestRunnerProtocolIntegration._pool
	_runner = _rp.TestRunnerProtocolIntegration._runner
	_run = _rp.TestRunnerProtocolIntegration._run
	_claim_one = _rp.TestRunnerProtocolIntegration._claim_one
	tearDown = _rp.TestRunnerProtocolIntegration.tearDown

	def setUp(self):
		frappe.set_user("Administrator")
		rn.set_replay_cache(rn.MemoryReplayCache())
		self.addCleanup(rn.set_replay_cache, None)
		self._runs, self._convs, self._pools = [], [], []
		sfx = frappe.generate_hash(length=6)
		self.pool, self.other_pool = self._pool(f"mp-{sfx}"), self._pool(f"mpo-{sfx}")
		conf = frappe._dict(
			{**frappe.conf, "huf_runner_api_enabled": 1, "huf_runner_pools": [self.pool, self.other_pool]}
		)
		p = patch.object(frappe, "conf", conf)
		p.start()
		self.addCleanup(p.stop)
		self.provider = self._provider(f"MPProv-{sfx}")
		self.model = self._model(f"mp-model-{sfx}", 1.0, 2.0)
		self.other_model = self._model(f"mp-other-{sfx}", 1.0, 2.0)
		self.agent = self._agent()
		self.ctx = self._runner(self.pool)
		self.runner = FakeRunner(self.ctx)
		self.log = _LogCapture()
		real_logger = frappe.logger
		captured = logging.getLogger("huf.test.model_proxy")
		captured.addHandler(self.log)
		captured.setLevel(logging.DEBUG)
		self.addCleanup(captured.removeHandler, self.log)

		def logger(module=None, *args, **kwargs):
			return captured if module in ("huf", "huf.runner") else real_logger(module, *args, **kwargs)

		lp = patch.object(frappe, "logger", side_effect=logger)
		lp.start()
		self.addCleanup(lp.stop)

	# fixtures ---------------------------------------------------------------
	def _provider(self, name):
		doc = frappe.get_doc(
			{"doctype": "AI Provider", "provider_name": name, "provider_brand": "openai", "api_key": SECRET}
		)
		doc.insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "AI Provider", doc.name, force=True, ignore_permissions=True)
		return doc.name

	def _model(self, name, cin, cout):
		doc = frappe.get_doc(
			{
				"doctype": "AI Model",
				"model_name": name,
				"provider": self.provider,
				"use_custom_pricing": 1,
				"input_cost_per_1m_tokens": cin,
				"output_cost_per_1m_tokens": cout,
			}
		)
		doc.insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "AI Model", doc.name, force=True, ignore_permissions=True)
		return doc.name

	def _agent(self):
		doc = frappe.get_doc(
			{
				"doctype": "Agent",
				"agent_name": f"mp-agent-{frappe.generate_hash(length=6)}",
				"instructions": "x",
				"provider": self.provider,
				"model": self.model,
				"runtime_pool": self.pool,
			}
		)
		doc.flags.ignore_links = True
		name = doc.insert(ignore_permissions=True).name
		frappe.db.commit()
		return name

	def _job(self):
		run = self._run()
		return run, self._claim_one(run)

	def _call(self, run, job, req=None, ctx=None):
		with patch.object(model_call, "_provider_completion", return_value=_fake_response()) as fake:
			out = dp.model_completion(ctx or self.ctx, run, job["lease_token"], json.dumps(req or REQ))
		return out, fake

	def assert_no_secret(self, *objs):
		for o in objs:
			self.assertNotIn(SECRET, json.dumps(o, default=str))
		for line in self.log.lines:
			self.assertNotIn(SECRET, line)

	# tests --------------------------------------------------------------------
	def test_completion_accounts_usage_and_never_returns_key(self):
		run, job = self._job()
		out, fake = self._call(run, job)
		self.assertEqual(out["message"]["content"], "pong")
		self.assertEqual(fake.call_args.kwargs["api_key"], SECRET)  # the key is used server side only
		self.assertEqual((out["usage"]["input_tokens"], out["usage"]["output_tokens"]), (1000, 500))
		self.assertAlmostEqual(out["usage"]["cost"], 0.002)
		self.assert_no_secret(out)
		self._call(run, job)
		row = frappe.db.get_value(
			"Agent Run", run, ["input_tokens", "output_tokens", "cost", "budget_spend_usd"], as_dict=True
		)
		self.assertEqual((row.input_tokens, row.output_tokens), (2000, 1000))
		self.assertAlmostEqual(row.cost, 0.004)
		self.assertAlmostEqual(row.budget_spend_usd, 0.004)
		# complete cannot under-report: the runner's own usage report is ignored for a proxied run
		res = dp.complete(
			self.ctx, run, job["lease_token"], {"status": "success", "output": "ok"}, {"input_tokens": 1}
		)
		self.assertAlmostEqual(res["cost"], 0.004)
		self.assertEqual(frappe.db.get_value("Agent Run", run, "input_tokens"), 2000)
		self.assertTrue(any('"model_proxy"' in line for line in self.log.lines))
		self.assert_no_secret(res)

	def test_auth_failures(self):
		with self.assertRaises(frappe.AuthenticationError):
			rn.authenticate(self.ctx.token_id, "1", "n", "bad-signature", "POST", "/api/method/x", b"{}")
		run, job = self._job()
		with self.assertRaises(dp.LeaseFenced):
			dp.model_completion(self.ctx, run, "forged.token", json.dumps(REQ))
		other_run, _ = self._job()
		with self.assertRaises(dp.LeaseFenced):  # lease of run A never authorizes run B
			dp.model_completion(self.ctx, other_run, job["lease_token"], json.dumps(REQ))

	def test_expired_lease_and_cancel(self):
		run, job = self._job()
		dp.expire_lease_now(run)
		with self.assertRaises(dp.LeaseFenced):
			self._call(run, job)
		run2, job2 = self._job()
		with patch.object(dp.model_proxy, "_cancel_requested", return_value=True):
			with self.assertRaises(dp.LeaseFenced):
				self._call(run2, job2)

	def test_wrong_pool_runner(self):
		run, job = self._job()
		other = self._runner(self.other_pool)
		with self.assertRaises(dp.LeaseFenced):
			self._call(run, job, ctx=other)
		self.assertEqual(frappe.db.get_value("Agent Run", run, "input_tokens") or 0, 0)

	def test_model_not_allowed_then_allowed(self):
		run, job = self._job()
		with self.assertRaises(dp.ModelNotAllowed):
			self._call(run, job, {**REQ, "model": self.other_model})
		with self.assertRaises(dp.ModelNotAllowed):
			self._call(run, job, {**REQ, "model": "gpt-anything"})
		agent = frappe.get_doc("Agent", self.agent)
		agent.append("allowed_models", {"model": self.other_model, "provider": self.provider})
		agent.flags.ignore_links = True
		agent.save(ignore_permissions=True)
		out, _ = self._call(run, job, {**REQ, "model": self.other_model})
		self.assertEqual(out["model"], self.other_model)

	def test_budget_exceeded(self):
		run, job = self._job()
		old = frappe.db.get_single_value("Agent Settings", "spend_cap_usd")
		self.addCleanup(frappe.db.set_single_value, "Agent Settings", "spend_cap_usd", old or 0)
		frappe.db.set_single_value("Agent Settings", "spend_cap_usd", 0.003)
		self._call(run, job)  # 0.002 spent
		self._call(run, job)  # 0.004 >= cap
		with self.assertRaises(RunBudgetExceeded):
			self._call(run, job)

	def test_forbidden_param_and_oversize(self):
		run, job = self._job()
		with self.assertRaises(dp.ProtocolError):
			self._call(run, job, {**REQ, "params": {"api_base": "http://evil.example"}})
		with patch.dict(frappe.conf, {"huf_runner_model_max_request_bytes": 50}):
			with self.assertRaises(dp.ProtocolError):
				self._call(run, job)

	def test_rate_limit(self):
		run, job = self._job()
		with patch.dict(frappe.conf, {"huf_runner_model_calls_per_min": 1}):
			self._call(run, job)
			with self.assertRaises(frappe.RateLimitExceededError):
				self._call(run, job)

	def test_provider_error_is_redacted(self):
		run, job = self._job()
		boom = RuntimeError(
			f"AuthenticationError: Incorrect API key provided: {SECRET} sk-live1234567890abcdef"
		)
		with patch.object(model_call, "_provider_completion", side_effect=boom):
			with self.assertRaises(dp.ProviderCallFailed) as cm:
				dp.model_completion(self.ctx, run, job["lease_token"], json.dumps(REQ))
		self.assertIsNone(cm.exception.__cause__)
		self.assertNotIn(SECRET, str(cm.exception))
		self.assertNotIn("sk-live1234567890abcdef", str(cm.exception))
		self.assert_no_secret(str(cm.exception))

	def test_streaming(self):
		run, job = self._job()
		chunks = [
			{"choices": [{"delta": {"content": "po"}}]},
			{"choices": [{"delta": {"content": "ng"}, "finish_reason": "stop"}]},
			{"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 500}},
		]
		with patch.object(model_call, "_provider_stream", return_value=iter(chunks)) as fake:
			resp = dp.model_stream(self.ctx, run, job["lease_token"], json.dumps(REQ))
			self.assertEqual(resp.mimetype, "text/event-stream")
			body = b"".join(resp.response).decode()
		self.assertEqual(fake.call_args.kwargs["api_key"], SECRET)
		events = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
		self.assertEqual([e["type"] for e in events], ["delta", "delta", "done"])
		self.assertEqual(events[-1]["message"]["content"], "pong")
		self.assertAlmostEqual(events[-1]["usage"]["cost"], 0.002)
		self.assertNotIn(SECRET, body)
		self.assert_no_secret()
		self.assertEqual(frappe.db.get_value("Agent Run", run, "output_tokens"), 500)

	def test_streaming_error_redacted_and_partial_usage_charged(self):
		run, job = self._job()

		def broken():
			yield {
				"choices": [{"delta": {"content": "p"}}],
				"usage": {"prompt_tokens": 10, "completion_tokens": 1},
			}
			raise RuntimeError(f"connection reset, key={SECRET}")

		with patch.object(model_call, "_provider_stream", return_value=broken()):
			body = b"".join(
				dp.model_stream(self.ctx, run, job["lease_token"], json.dumps(REQ)).response
			).decode()
		self.assertIn('"type": "error"', body)
		self.assertNotIn(SECRET, body)
		self.assert_no_secret()
		self.assertEqual(frappe.db.get_value("Agent Run", run, "input_tokens"), 10)

	def test_stream_checks_run_before_response(self):
		run, job = self._job()
		dp.expire_lease_now(run)
		with self.assertRaises(dp.LeaseFenced):
			dp.model_stream(self.ctx, run, job["lease_token"], json.dumps(REQ))

	def test_disabled_by_conf(self):
		run, job = self._job()
		with patch.dict(frappe.conf, {"huf_runner_model_proxy": 0}):
			with self.assertRaises(frappe.PermissionError):
				self._call(run, job)
