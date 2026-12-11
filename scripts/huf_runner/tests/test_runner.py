import ast
import threading
import time
import unittest
from pathlib import Path

from huf_runner import runner as rn
from huf_runner.client import AuthError

from .fakes import FakeApi, job, reply, scripted_llm, tool_call

PKG = Path(__file__).resolve().parents[1]


class TestRunnerProcess(unittest.TestCase):
	def test_serve_registers_claims_runs_and_completes(self):
		api = FakeApi(jobs=[job("R1"), job("R2")])
		api.llm = scripted_llm(reply("a"), reply("b"))
		r = rn.Runner(
			api,
			concurrency=2,
			claim_wait_s=0,
			heartbeat_s=0.01,
			loop_kwargs={"poll_s": 0},
		)
		r.serve(max_jobs_total=2)
		self.assertEqual(api.registered[0], {"max_concurrency": 2})
		self.assertEqual(set(api.completed), {"R1", "R2"})
		self.assertGreaterEqual(api.heartbeats, 0)

	def test_lease_renewed_and_cancel_propagates(self):
		api = FakeApi(jobs=[job("R1", lease_s=3)])
		api.cancel = True
		gate = threading.Event()

		def llm(*a, **k):
			gate.wait(3)  # let the lease thread renew and see cancel_requested
			return reply("never used")

		api.llm = llm
		r = rn.Runner(api, claim_wait_s=0, heartbeat_s=60)
		t = threading.Thread(target=r.serve, kwargs={"max_jobs_total": 1})
		t.start()
		deadline = time.time() + 5
		while api.renews == 0 and time.time() < deadline:
			time.sleep(0.05)
		gate.set()
		t.join(10)
		self.assertGreaterEqual(api.renews, 1)
		self.assertEqual(api.completed["R1"][0]["status"], "cancelled")

	def test_fenced_lease_abandons_run_without_complete(self):
		api = FakeApi(jobs=[job("R1", lease_s=3)])
		api.fence = True
		gate = threading.Event()

		def llm(*a, **k):
			gate.wait(3)
			return reply("late")

		api.llm = llm
		r = rn.Runner(api, claim_wait_s=0, heartbeat_s=60)
		t = threading.Thread(target=r.serve, kwargs={"max_jobs_total": 1})
		t.start()
		deadline = time.time() + 5
		while api.renews == 0 and time.time() < deadline:
			time.sleep(0.05)
		time.sleep(0.1)
		gate.set()
		t.join(10)
		self.assertEqual(api.completed, {})

	def test_crash_in_loop_is_survived(self):
		api = FakeApi(jobs=[job("R1")])
		api.fence = False
		api.llm = lambda *a, **k: (_ for _ in ()).throw(MemoryError("x"))
		r = rn.Runner(api, claim_wait_s=0, heartbeat_s=60)
		r.serve(max_jobs_total=1)  # MemoryError is an Exception subclass: completes Failed
		self.assertEqual(api.completed["R1"][0]["status"], "failed")

	def test_rejected_token_stops_serve(self):
		class Rejecting(FakeApi):
			def claim_job(self, *a, **k):
				raise AuthError(401, "revoked")

		r = rn.Runner(Rejecting(), claim_wait_s=0, heartbeat_s=60)
		r.serve()  # returns instead of looping forever

	def test_main_requires_url_and_token(self):
		import os

		old = os.environ.pop("HUF_RUNNER_TOKEN", None)
		try:
			self.assertEqual(rn.main(["--url", "https://x.example"]), 2)
			os.environ["HUF_RUNNER_TOKEN"] = "a.b"
			self.assertEqual(rn.main(["--url", "http://x.example"]), 2)  # plain http without --insecure-dev
		finally:
			os.environ.pop("HUF_RUNNER_TOKEN", None)
			if old:
				os.environ["HUF_RUNNER_TOKEN"] = old

	def test_cli_defaults_to_proxy_without_key_lease(self):
		import os

		keep = {k: os.environ.pop(k, None) for k in ("HUF_RUNNER_RAW_KEY_LEASE", "HUF_RUNNER_STREAM")}
		try:
			a = rn.parse_args([])
			self.assertFalse(a.raw_key_lease)
			self.assertFalse(a.stream)
			self.assertTrue(rn.parse_args(["--raw-key-lease", "--stream"]).raw_key_lease)
			os.environ["HUF_RUNNER_STREAM"] = "1"
			self.assertTrue(rn.parse_args([]).stream)
		finally:
			os.environ.pop("HUF_RUNNER_STREAM", None)
			for k, v in keep.items():
				if v is not None:
					os.environ[k] = v

	def test_runner_never_leases_a_key_by_default(self):
		api = FakeApi(jobs=[job("R1")])
		api.llm = scripted_llm(reply("a"))
		rn.Runner(api, claim_wait_s=0, heartbeat_s=60).serve(max_jobs_total=1)
		self.assertEqual(api.credentials, 0)
		self.assertEqual(len(api.model_requests), 1)

	def test_token_not_a_cli_flag(self):
		with self.assertRaises(SystemExit):
			rn.parse_args(["--token", "x"])


class TestStandaloneGuards(unittest.TestCase):
	def test_no_frappe_or_huf_imports(self):
		bad = []
		for path in PKG.rglob("*.py"):
			for node in ast.walk(ast.parse(path.read_text())):
				names = []
				if isinstance(node, ast.Import):
					names = [a.name for a in node.names]
				elif isinstance(node, ast.ImportFrom) and node.level == 0:
					names = [node.module or ""]
				bad += [f"{path.name}: {n}" for n in names if n.split(".")[0] in ("frappe", "huf")]
		self.assertEqual(bad, [])

	def test_dockerfile_runs_non_root(self):
		lines = [ln.strip() for ln in (PKG / "Dockerfile").read_text().splitlines()]
		users = [ln for ln in lines if ln.startswith("USER ")]
		self.assertTrue(users and users[-1] != "USER root" and users[-1] != "USER 0")
