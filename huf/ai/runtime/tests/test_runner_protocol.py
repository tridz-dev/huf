"""Runner job protocol conformance (T01-PR8).

``FakeRunner`` drives the protocol in-process (reused by T01-PR9). Unit classes need no
site; ``TestRunnerProtocolIntegration`` needs a bench.
"""

import ast
import inspect
import time
import unittest
from unittest.mock import patch

import frappe

from huf.ai.runtime import dispatcher as dp
from huf.ai.runtime import runners as rn

CALLS: list = []


@frappe.whitelist()
def fake_tool(**kwargs):
	"""Tool handler used by the conformance tests: records each real execution."""
	CALLS.append({"user": frappe.session.user, **kwargs})
	return {"echo": kwargs.get("x"), "user": frappe.session.user, "run": kwargs.get("agent_run_id")}


KEY = b"k" * 32


class TestLeaseToken(unittest.TestCase):
	def test_roundtrip(self):
		tok = dp.mint_lease_token(KEY, "R1", 2, "RUN-A", int(time.time()) + 60)
		data = dp.read_lease_token(KEY, tok, "R1", "RUN-A")
		self.assertEqual((data["run"], data["attempt"], data["runner"]), ("R1", 2, "RUN-A"))

	def test_cross_run_and_cross_runner_rejected(self):
		tok = dp.mint_lease_token(KEY, "R1", 1, "RUN-A", int(time.time()) + 60)
		with self.assertRaises(dp.LeaseFenced):
			dp.read_lease_token(KEY, tok, "R2", "RUN-A")
		with self.assertRaises(dp.LeaseFenced):
			dp.read_lease_token(KEY, tok, "R1", "RUN-B")

	def test_expired_tampered_and_wrong_key(self):
		tok = dp.mint_lease_token(KEY, "R1", 1, "RUN-A", int(time.time()) - 1)
		with self.assertRaises(dp.LeaseFenced):
			dp.read_lease_token(KEY, tok, "R1", "RUN-A")
		good = dp.mint_lease_token(KEY, "R1", 1, "RUN-A", int(time.time()) + 60)
		forged = dp.mint_lease_token(b"x" * 32, "R1", 1, "RUN-A", int(time.time()) + 60)
		with self.assertRaises(dp.LeaseFenced):
			dp.read_lease_token(KEY, forged, "R1", "RUN-A")
		with self.assertRaises(dp.LeaseFenced):
			dp.read_lease_token(KEY, good.split(".")[0] + ".AAAA", "R1", "RUN-A")
		for junk in ("", None, "nodot", "a.b.c"):
			with self.assertRaises(dp.LeaseFenced):
				dp.read_lease_token(KEY, junk, "R1", "RUN-A")


class TestEventValidation(unittest.TestCase):
	def test_ok(self):
		evs = dp.validate_events([{"seq": 1, "type": "text_delta", "data": "a"}, {"seq": 2, "type": "log"}])
		self.assertEqual(len(evs), 2)
		self.assertEqual(len(dp.validate_events('[{"seq": 5, "type": "status"}]')), 1)

	def test_rejects(self):
		bad = [
			[],
			"nope",
			[{"seq": 0, "type": "x"}],
			[{"seq": True, "type": "x"}],
			[{"seq": 1, "type": "x"}, {"seq": 3, "type": "x"}],
			[{"seq": 1, "type": "Bad Type"}],
			[{"seq": 1, "type": "x", "data": "a" * (dp.MAX_EVENT_BYTES + 1)}],
			[{"seq": i + 1, "type": "x"} for i in range(dp.MAX_EVENTS_PER_BATCH + 1)],
		]
		for b in bad:
			with self.assertRaises(dp.ProtocolError, msg=str(b)[:60]):
				dp.validate_events(b)


class TestRoutingFlags(unittest.TestCase):
	def test_runner_pools_parsing(self):
		with patch.object(frappe, "conf", frappe._dict(huf_runner_pools="a, b")):
			self.assertEqual(dp.runner_pools(), {"a", "b"})
		with patch.object(frappe, "conf", frappe._dict(huf_runner_pools=["c"])):
			self.assertTrue(dp.is_runner_pool("c"))
			self.assertFalse(dp.is_runner_pool(None))

	def test_defer_is_dark_when_api_disabled(self):
		with patch.object(frappe, "conf", frappe._dict(huf_runner_pools=["p"])):
			self.assertFalse(dp.defer_to_runner("any-agent"))


class TestApiSurface(unittest.TestCase):
	def test_job_endpoints_take_no_identity(self):
		import huf.api.runner as api

		for name in (
			"claim_job",
			"renew_lease",
			"lease_state",
			"post_events",
			"request_tool",
			"checkpoint",
			"lease_credential",
			"complete",
		):
			params = set(inspect.signature(getattr(api, name)).parameters)
			self.assertFalse(params & {"user", "owner", "runner", "pool", "agent", "attempt"}, name)
			if name != "claim_job":
				self.assertIn("lease_token", params, name)

	def test_decide_is_not_guest(self):
		import huf.api.runner as api

		tree = ast.parse(inspect.getsource(api.decide_tool_call))
		decos = [ast.unparse(d) for d in tree.body[0].decorator_list]
		self.assertFalse(any("allow_guest" in d for d in decos))


class FakeRunner:
	"""In-process runner speaking the protocol through ``dispatcher`` (auth context given)."""

	def __init__(self, ctx):
		self.ctx = ctx
		self.seq = 0

	def claim(self, n=1):
		return dp.claim_job(self.ctx, n, 0)["jobs"]

	def events(self, job, *types, key=None):
		evs = []
		for t in types:
			self.seq += 1
			evs.append({"seq": self.seq, "type": t, "data": t})
		return dp.post_events(self.ctx, job["run_id"], job["lease_token"], evs, key or f"k{self.seq}")

	def tool(self, job, call_id, x=1, name="t01pr8_echo", **extra):
		call = {"tool_name": name, "call_id": call_id, "args": {"x": x, **extra}}
		return dp.request_tool(self.ctx, job["run_id"], job["lease_token"], call)

	def complete(self, job, output="done", status="success"):
		return dp.complete(
			self.ctx,
			job["run_id"],
			job["lease_token"],
			{"status": status, "output": output},
			{"input_tokens": 10, "output_tokens": 5},
		)


class TestRunnerProtocolIntegration(unittest.TestCase):
	"""Bench: claim -> events -> tool (approval) -> complete; expiry; cancel; fencing."""

	def setUp(self):
		frappe.set_user("Administrator")
		CALLS.clear()
		rn.set_replay_cache(rn.MemoryReplayCache())
		self.addCleanup(rn.set_replay_cache, None)
		self._runs, self._convs, self._pools = [], [], []
		suffix = frappe.generate_hash(length=6)
		self.pool = self._pool(f"t8-{suffix}")
		self.other_pool = self._pool(f"t8o-{suffix}")
		conf = frappe._dict(
			{**frappe.conf, "huf_runner_api_enabled": 1, "huf_runner_pools": [self.pool, self.other_pool]}
		)
		self._conf = patch.object(frappe, "conf", conf)
		self._conf.start()
		self.addCleanup(self._conf.stop)
		self.tool = self._tool("t01pr8_echo", confirm=0)
		self.tool_c = self._tool("t01pr8_confirm", confirm=1)
		self._tool("t01pr8_not_attached", confirm=0)
		self.agent = self._agent(self.pool, [self.tool, self.tool_c])
		self.ctx = self._runner(self.pool)
		self.runner = FakeRunner(self.ctx)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		# claim/complete commit, so remove what this test created (keeps other suites clean).
		for doctype, filters in (
			("Agent Tool Call", {"agent_run": ["in", self._runs]}),
			("Agent Message", {"agent_run": ["in", self._runs]}),
			("Agent Run", {"name": ["in", self._runs]}),
			("Agent Conversation", {"name": ["in", self._convs]}),
			("Agent", {"runtime_pool": ["in", self._pools]}),
			("Runner Token", {"pool": ["in", self._pools]}),
			("Runner", {"pool": ["in", self._pools]}),
			("Runtime Pool", {"name": ["in", self._pools]}),
		):
			for name in frappe.get_all(doctype, filters=filters, pluck="name"):
				frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		frappe.db.commit()

	# fixtures ---------------------------------------------------------------
	def _pool(self, name):
		doc = frappe.get_doc({"doctype": "Runtime Pool", "pool_name": name, "queue_name": "huf-" + name})
		self._pools.append(doc.insert(ignore_permissions=True).name)
		return doc.name

	def _runner(self, pool):
		out = rn.create_runner(f"r-{frappe.generate_hash(length=6)}", pool)
		frappe.db.set_value("Runner", out["runner"], "status", "Online")
		return rn.AuthContext(out["runner"], pool, out["token_id"])

	def _tool(self, name, confirm):
		if not frappe.db.exists("Agent Tool Type", "Custom"):
			frappe.get_doc({"doctype": "Agent Tool Type", "name1": "Custom", "__newname": "Custom"}).insert(
				ignore_permissions=True, ignore_if_duplicate=True
			)
		existing = frappe.db.get_value("Agent Tool Function", {"tool_name": name})
		if existing:
			frappe.db.set_value("Agent Tool Function", existing, "requires_confirmation", confirm)
			return existing
		doc = frappe.get_doc(
			{
				"doctype": "Agent Tool Function",
				"tool_name": name,
				"description": "t01pr8",
				"tool_type": frappe.db.get_value("Agent Tool Type", {}) or "Custom",
				"types": "Custom Function",
				"function_path": "huf.ai.runtime.tests.test_runner_protocol.fake_tool",
				"requires_confirmation": confirm,
				"params": '{"type": "object", "properties": {"x": {"type": "integer"}}}',
			}
		)
		doc.flags.ignore_links = True
		return doc.insert(ignore_permissions=True).name

	def _agent(self, pool, tools):
		provider = frappe.db.get_value("AI Provider", {}) or (
			frappe.get_doc({"doctype": "AI Provider", "provider_name": "T8Prov", "provider_brand": "openai"})
			.insert(ignore_permissions=True)
			.name
		)
		model = frappe.db.get_value("AI Model", {}) or (
			frappe.get_doc({"doctype": "AI Model", "model_name": "t8-model", "provider": provider})
			.insert(ignore_permissions=True)
			.name
		)
		doc = frappe.get_doc(
			{
				"doctype": "Agent",
				"agent_name": f"t8-agent-{frappe.generate_hash(length=6)}",
				"instructions": "x",
				"provider": provider,
				"model": model,
				"runtime_pool": pool,
				"agent_tool": [{"tool": t} for t in tools],
			}
		)
		doc.flags.ignore_links = True
		return doc.insert(ignore_permissions=True).name

	def _run(self, agent=None):
		conv = frappe.get_doc({"doctype": "Agent Conversation", "title": "t8", "agent": agent or self.agent})
		conv.flags.ignore_mandatory = True
		conv.flags.ignore_links = True
		conv.insert(ignore_permissions=True)
		self._convs.append(conv.name)
		run = frappe.get_doc(
			{
				"doctype": "Agent Run",
				"conversation": conv.name,
				"agent": agent or self.agent,
				"prompt": "p",
				"status": "Queued",
			}
		)
		run.flags.ignore_mandatory = True
		run.flags.ignore_links = True
		run.insert(ignore_permissions=True)
		self._runs.append(run.name)
		frappe.db.commit()
		return run.name

	def _claim_one(self, run):
		jobs = [j for j in self.runner.claim(5) if j["run_id"] == run]
		self.assertEqual(len(jobs), 1, "run not claimed")
		return jobs[0]

	# tests --------------------------------------------------------------------
	def test_claim_returns_signed_manifest_and_lease(self):
		from huf.ai.runtime.core.manifest import verify
		from huf.ai.runtime.manifest_builder import signing_keys

		run = self._run()
		job = self._claim_one(run)
		row = frappe.db.get_value("Agent Run", run, ["status", "attempt", "lease_owner"], as_dict=True)
		self.assertEqual(
			(row.status, row.attempt, row.lease_owner), ("Started", 1, f"runner:{self.ctx.runner}")
		)
		m = verify(job["manifest"], signing_keys(), self.ctx.runner)
		self.assertEqual(m.run_id, run)
		self.assertNotIn(run, [j["run_id"] for j in self.runner.claim(5)], "double claim")

	def test_other_pool_runner_cannot_claim(self):
		run = self._run()
		other = FakeRunner(self._runner(self.other_pool))
		self.assertNotIn(run, [j["run_id"] for j in other.claim(5)])
		self.assertEqual(frappe.db.get_value("Agent Run", run, "status"), "Queued")

	def test_non_runner_pool_claims_nothing(self):
		with patch.dict(frappe.conf, {"huf_runner_pools": []}):
			self.assertEqual(dp.claim_job(self.ctx, 1, 0)["jobs"], [])

	def test_e2e_events_tool_approval_complete(self):
		run = self._run()
		job = self._claim_one(run)
		r = self.runner.events(job, "status", "text_delta", key="b1")
		self.assertEqual((r["accepted"], r["next_seq"], r["duplicate"]), (2, 3, False))
		self.assertTrue(self.runner.events(job, "x", key="b1")["duplicate"])  # same key -> no re-publish
		self.runner.seq -= 1
		out = self.runner.tool(job, "c1", x=7, user="Administrator", agent_run_id="FORGED")
		self.assertEqual(out["status"], "ok", out)
		self.assertEqual(out["result"]["echo"], 7)
		self.assertEqual(out["result"]["run"], run)  # server-side identity wins over payload
		self.assertEqual(CALLS[-1]["user"], frappe.db.get_value("Agent Run", run, "owner"))
		again = self.runner.tool(job, "c1", x=7)
		self.assertTrue(again["replayed"])
		self.assertEqual(len(CALLS), 1, "duplicate tool side effect")
		self.assertEqual(self.runner.tool(job, "c2", name="t01pr8_not_attached")["status"], "denied")
		self.assertEqual(self.runner.tool(job, "c3", name="t01pr8_confirm")["status"], "approval_required")
		self.assertEqual(self.runner.tool(job, "c3", name="t01pr8_confirm")["status"], "approval_required")
		self.assertEqual(len(CALLS), 1)
		dp.decide_tool_call(run, "c3", True)
		self.assertEqual(self.runner.tool(job, "c3", name="t01pr8_confirm")["status"], "ok")
		self.assertEqual(len(CALLS), 2)
		self.assertEqual(self.runner.tool(job, "c4", name="t01pr8_confirm")["status"], "approval_required")
		dp.decide_tool_call(run, "c4", False)
		self.assertEqual(self.runner.tool(job, "c4", name="t01pr8_confirm")["status"], "denied")
		ck = dp.checkpoint(self.ctx, run, job["lease_token"], "s3://b/ckpt-1")
		self.assertTrue(ck["stored"])
		done = self.runner.complete(job, output="hello")
		self.assertEqual(done["status"], "Success")
		row = frappe.db.get_value(
			"Agent Run", run, ["status", "response", "total_tokens", "lease_owner"], as_dict=True
		)
		self.assertEqual(
			(row.status, row.response, row.total_tokens, row.lease_owner), ("Success", "hello", 15, None)
		)
		with self.assertRaises(dp.LeaseFenced):  # finished: token no longer acts
			self.runner.tool(job, "c9")

	def test_out_of_order_events_rejected(self):
		job = self._claim_one(self._run())
		with self.assertRaises(dp.ProtocolError):
			dp.post_events(self.ctx, job["run_id"], job["lease_token"], [{"seq": 2, "type": "x"}], "k")

	def test_cross_run_token_rejected(self):
		a, b = self._run(), self._run()
		jobs = {j["run_id"]: j for j in self.runner.claim(5)}
		ja, jb = jobs[a], jobs[b]
		with self.assertRaises(dp.LeaseFenced):
			dp.renew_lease(self.ctx, b, ja["lease_token"])
		with self.assertRaises(dp.LeaseFenced):
			dp.complete(self.ctx, a, jb["lease_token"], {"status": "success"})
		with self.assertRaises(dp.LeaseFenced):  # another runner in the same pool, valid own auth
			dp.renew_lease(self._runner(self.pool), a, ja["lease_token"])

	def test_lease_expiry_requeue_and_stale_attempt_fenced(self):
		from huf.ai.runtime import leases

		run = self._run()
		job = self._claim_one(run)
		self.runner.tool(job, "w1", x=1)
		dp.expire_lease_now(run)
		with self.assertRaises(dp.LeaseFenced):
			dp.renew_lease(self.ctx, run, job["lease_token"])
		frappe.db.set_value("Agent Run", run, "max_attempts", 2)
		out = leases.recover_expired()
		self.assertIn(run, out["requeued"])
		job2 = self._claim_one(run)
		self.assertEqual(job2["attempt"], 2)
		with self.assertRaises(dp.LeaseFenced):  # stale attempt token
			dp.post_events(self.ctx, run, job["lease_token"], [{"seq": 1, "type": "x"}], "z")
		self.assertTrue(self.runner.tool(job2, "w1", x=1)["replayed"])  # no duplicated side effect
		self.assertEqual(len(CALLS), 1)
		self.assertEqual(self.runner.complete(job2)["status"], "Success")

	def test_cancel_signals_and_completes_failed(self):
		from huf.ai.run_control import cancel_agent_run

		run = self._run()
		job = self._claim_one(run)
		self.assertFalse(dp.lease_state(self.ctx, run, job["lease_token"])["cancel_requested"])
		cancel_agent_run(run)
		self.assertTrue(dp.renew_lease(self.ctx, run, job["lease_token"])["cancel_requested"])
		self.assertEqual(self.runner.complete(job)["status"], "Failed")

	def test_cancelled_queued_run_not_claimed(self):
		from huf.ai.run_control import cancel_agent_run

		run = self._run()
		cancel_agent_run(run)
		self.assertNotIn(run, [j["run_id"] for j in self.runner.claim(5)])
		self.assertEqual(frappe.db.get_value("Agent Run", run, "status"), "Failed")

	def test_credential_lease_flagged_and_scoped(self):
		run = self._run()
		job = self._claim_one(run)
		with self.assertRaises(frappe.PermissionError):
			dp.lease_credential(self.ctx, run, job["lease_token"])
		with patch.dict(frappe.conf, {"huf_runner_credential_lease": 1}):
			with self.assertRaises(frappe.PermissionError) as cm:  # pool opt-in is off by default
				dp.lease_credential(self.ctx, run, job["lease_token"])
			self.assertIn("model proxy", str(cm.exception))
			frappe.db.set_value("Runtime Pool", self.ctx.pool, "allow_raw_provider_key_lease", 1)
			cred = dp.lease_credential(self.ctx, run, job["lease_token"])
			self.assertEqual(cred["attempt"], 1)
			self.assertLessEqual(cred["expires_at"], int(time.time()) + dp.lease_ttl() + 2)
			dp.expire_lease_now(run)
			with self.assertRaises(dp.LeaseFenced):
				dp.lease_credential(self.ctx, run, job["lease_token"])

	def test_decide_permission_denied_for_other_user(self):
		run = self._run()
		user = "t8-other@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "t8"}).insert(
				ignore_permissions=True
			)
		frappe.set_user(user)
		with self.assertRaises(frappe.PermissionError):
			dp.decide_tool_call(run, "c1", True)

	def test_drainer_defers_to_online_runner_and_falls_back(self):
		self.assertTrue(dp.defer_to_runner(self.agent))
		frappe.db.set_value("Runner", self.ctx.runner, "status", "Offline")
		self.assertFalse(dp.defer_to_runner(self.agent))  # fallback to RQ worker
		with patch.dict(frappe.conf, {"huf_runner_fallback_to_worker": 0}):
			self.assertTrue(dp.defer_to_runner(self.agent))
		with patch.dict(frappe.conf, {"huf_runner_api_enabled": 0}):
			self.assertFalse(dp.defer_to_runner(self.agent))
