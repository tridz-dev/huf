"""Queue router tests (T01-PR1). Unit tests mock frappe; the integration
class runs on a bench (needs redis)."""

import pathlib
import re
import unittest
from unittest.mock import patch

import frappe

from huf.ai.runtime import queues as q

AI_DIR = pathlib.Path(__file__).resolve().parents[2]


class _Conf(dict):
	pass


class TestResolveQueue(unittest.TestCase):
	def _resolve(self, conf, kind, **kw):
		with patch.object(q.frappe, "conf", _Conf(conf), create=True), patch.object(q.frappe, "log_error"):
			return q.resolve_queue(kind, **kw)

	def test_default_map_is_legacy(self):
		expected = {
			"agent_run_interactive": "default", "agent_run_background": "default",
			"code_execution": "code-execution", "flow_step": "default",
			"knowledge": "default", "ocr": "default", "automation": "long", "housekeeping": "default",
		}
		for kind, queue in expected.items():
			self.assertEqual(self._resolve({}, kind), (queue, None))

	def test_unknown_kind_defaults(self):
		self.assertEqual(self._resolve({}, "nope"), ("default", None))

	def test_mapping_string_and_dict(self):
		conf = {"huf_queue_map": {"agent_run_interactive": "huf-interactive",
			"code_execution": {"queue": "huf-code", "timeout": "900"}}}
		self.assertEqual(self._resolve(conf, "agent_run_interactive"), ("huf-interactive", None))
		self.assertEqual(self._resolve(conf, "code_execution"), ("huf-code", 900))

	def test_json_string_conf(self):
		conf = {"huf_queue_map": '{"knowledge": "huf-know"}'}
		self.assertEqual(self._resolve(conf, "knowledge")[0], "huf-know")

	def test_bad_names_and_garbage_fall_back(self):
		for bad in ("Bad Name", "UPPER", "a" * 41, "", "x;y", 5, None):
			conf = {"huf_queue_map": {"flow_step": bad}}
			self.assertEqual(self._resolve(conf, "flow_step")[0], "default", bad)
		self.assertEqual(self._resolve({"huf_queue_map": "{not json"}, "flow_step")[0], "default")
		self.assertEqual(self._resolve({"huf_queue_map": [1]}, "flow_step")[0], "default")

	def test_legacy_queue_override(self):
		self.assertEqual(self._resolve({}, "code_execution", legacy_queue="long"), ("long", None))

	def test_name_validation(self):
		self.assertTrue(q.valid_queue_name("huf-interactive"))
		self.assertFalse(q.valid_queue_name("a_b"))


class TestEnqueueJob(unittest.TestCase):
	def _run(self, conf, kind="agent_run_interactive", workers=True, **kw):
		with patch.object(q.frappe, "conf", _Conf(conf), create=True), \
			patch.object(q.frappe, "log_error") as log, \
			patch.object(q.frappe, "enqueue") as enq, \
			patch.object(q, "_queue_has_workers", return_value=workers):
			q.enqueue_job(kind, "a.b.c", **kw)
		return enq, log

	def test_default_identical_to_legacy(self):
		enq, _ = self._run({}, timeout=600, conversation_id="x")
		enq.assert_called_once_with("a.b.c", queue="default", timeout=600, conversation_id="x")

	def test_mapped_queue_with_worker(self):
		enq, _ = self._run({"huf_queue_map": {"agent_run_interactive": "huf-interactive"}}, timeout=600)
		self.assertEqual(enq.call_args.kwargs["queue"], "huf-interactive")

	def test_workerless_falls_back_and_logs(self):
		enq, log = self._run({"huf_queue_map": {"agent_run_interactive": "huf-interactive"}}, workers=False)
		self.assertEqual(enq.call_args.kwargs["queue"], "default")
		log.assert_called_once()

	def test_strict_throws(self):
		conf = {"huf_queue_map": {"agent_run_interactive": "huf-interactive"}, "huf_queue_strict": 1}
		with patch.object(q.frappe, "throw", side_effect=RuntimeError("no worker")):
			with self.assertRaises(RuntimeError):
				self._run(conf, workers=False)

	def test_timeout_floor_never_lowers(self):
		conf = {"huf_queue_map": {"code_execution": {"queue": "huf-code", "timeout": 100}}}
		enq, _ = self._run(conf, kind="code_execution", timeout=300)
		self.assertEqual(enq.call_args.kwargs["timeout"], 300)
		conf["huf_queue_map"]["code_execution"]["timeout"] = 900
		enq, _ = self._run(conf, kind="code_execution", timeout=300)
		self.assertEqual(enq.call_args.kwargs["timeout"], 900)

	def test_worker_probe_failure_does_not_block(self):
		with patch.object(q.frappe, "conf", _Conf({"huf_queue_map": {"knowledge": "huf-k"}}), create=True), \
			patch.object(q.frappe, "enqueue") as enq, \
			patch.object(q, "_queue_has_workers", side_effect=RuntimeError("redis down")):
			q.enqueue_job("knowledge", "a.b")
		self.assertEqual(enq.call_args.kwargs["queue"], "huf-k")


class TestCallSiteGolden(unittest.TestCase):
	"""Default conf: every call site lands on its historical queue."""

	def test_no_bare_queue_default_literals(self):
		offenders = []
		for sub in ("agent", "orchestration"):
			for p in (AI_DIR / sub).rglob("*.py"):
				if "tests" in p.parts:
					continue
				for i, line in enumerate(p.read_text().splitlines(), 1):
					if re.search(r'queue\s*=\s*"default"', line):
						offenders.append(f"{p.relative_to(AI_DIR)}:{i}")
		self.assertEqual(offenders, [])

	def test_no_bare_frappe_enqueue_in_routed_modules(self):
		files = ["agent/integration.py", "agent/scheduler.py", "orchestration/scheduler.py",
			"flow/nodes/subflow.py", "tools/code_execution.py", "tools/ssh_execution.py"]
		for f in files:
			self.assertNotIn("frappe.enqueue(", (AI_DIR / f).read_text(), f)

	def test_golden_queue_per_method(self):
		src = {f: (AI_DIR / f).read_text() for f in
			["agent/integration.py", "agent/scheduler.py", "orchestration/scheduler.py", "flow/nodes/subflow.py", "tools/ssh_execution.py"]}
		expect = {
			"_run_queued_agent": "agent_run_interactive", "run_agent_sync": "agent_run_background",
			"generate_conversation_title": "housekeeping", "run_background_summarization": "housekeeping",
			"execute_next_step": "flow_step", "execute_scheduled_agent": "automation",
			"run_flow": "flow_step", "ssh_execution.execute_job": "code_execution",
		}
		for meth, kind in expect.items():
			hits = [m for s in src.values() for m in re.findall(
				r'enqueue_job\(\s*"(\w+)",\s*"[\w.]*' + re.escape(meth) + '"', s)]
			self.assertTrue(hits, meth)
			self.assertEqual(set(hits), {kind}, meth)
			self.assertEqual(q.DEFAULT_QUEUE_MAP[kind], {
				"agent_run_interactive": "default", "agent_run_background": "default",
				"housekeeping": "default", "flow_step": "default", "automation": "long",
				"code_execution": "code-execution"}[kind])


class TestDoctorUnit(unittest.TestCase):
	def test_health_warns_on_workerless(self):
		from huf.ai.runtime import doctor

		def stats(name):
			return {"queue": name, "length": 1, "registered": True, "workers": 0 if name == "code-execution" else 1, "oldest_job_age_s": 3}

		with patch.object(doctor, "_queue_stats", side_effect=stats), \
			patch.object(q.frappe, "conf", _Conf({}), create=True):
			out = doctor.queue_health()
		names = [r["queue"] for r in out["queues"]]
		self.assertEqual(names, ["code-execution", "default", "long"])
		self.assertEqual(len(out["warnings"]), 1)
		self.assertIn("code-execution", out["warnings"][0])
		self.assertEqual(out["kinds"]["code_execution"], "code-execution")

	def test_health_warns_on_unregistered(self):
		from huf.ai.runtime import doctor

		def stats(name):
			return {"queue": name, "registered": name != "code-execution", "length": 0, "workers": 1, "oldest_job_age_s": None}

		with patch.object(doctor, "_queue_stats", side_effect=stats), \
			patch.object(q.frappe, "conf", _Conf({}), create=True):
			out = doctor.queue_health()
		self.assertEqual(len(out["warnings"]), 1)
		self.assertIn("common_site_config", out["warnings"][0])

	def test_doctor_lists_mapped_queue(self):
		from huf.ai.runtime import doctor

		with patch.object(q.frappe, "conf", _Conf({"huf_queue_map": {"knowledge": "huf-k"}}), create=True):
			self.assertIn("huf-k", doctor.huf_queues())


class TestQueueHealthIntegration(unittest.TestCase):
	"""Needs a live bench (redis)."""

	def test_api_requires_system_manager(self):
		from huf.ai.runtime.api import queue_health

		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				queue_health()
		finally:
			frappe.set_user("Administrator")

	def test_api_reports_all_queues(self):
		from huf.ai.runtime.api import queue_health

		frappe.set_user("Administrator")
		out = queue_health()
		names = {r["queue"] for r in out["queues"]}
		self.assertTrue({"default", "long", "code-execution"} <= names)
		for r in out["queues"]:
			self.assertIn("workers", r)
			if r["registered"]:
				self.assertIsInstance(r["length"], int)
			else:
				self.assertTrue(any(r["queue"] in w for w in out["warnings"]))

	def test_workerless_mapped_queue_falls_back_with_real_redis(self):
		frappe.set_user("Administrator")
		conf = _Conf({"huf_queue_map": {"knowledge": "huf-test-noworker"}})
		with patch.object(q.frappe, "conf", conf, create=True), patch.object(q.frappe, "log_error"), \
			patch.object(q.frappe, "enqueue") as enq:
			q.enqueue_job("knowledge", "frappe.ping")
		self.assertEqual(enq.call_args.kwargs["queue"], "default")

	def test_worker_count_zero_for_unused_queue(self):
		from huf.ai.runtime.doctor import worker_count

		self.assertEqual(worker_count("huf-test-noworker"), 0)


def _mark_processed(key):
	frappe.cache.set(f"huf-it:{key}", "done", ex=120)


class TestRealWorkerRouting(unittest.TestCase):
	"""Needs: common_site_config workers{"huf-it-q": {...}} and
	`bench worker --queue huf-it-q` running. Skipped otherwise."""

	QUEUE = "huf-it-q"

	def setUp(self):
		from huf.ai.runtime.doctor import is_registered, worker_count

		try:
			ok = is_registered(self.QUEUE) and worker_count(self.QUEUE) > 0
		except Exception:
			ok = False
		if not ok:
			self.skipTest(f"no registered worker on {self.QUEUE}")

	def test_mapped_queue_job_processed_by_dedicated_worker(self):
		import time
		import uuid

		key = f"huf-it-{uuid.uuid4().hex}"
		with patch.object(q, "_load_conf_map", return_value={"agent_run_interactive": self.QUEUE}):
			job = q.enqueue_job("agent_run_interactive", "huf.ai.runtime.tests.test_queues._mark_processed",
				timeout=60, key=key)
		self.assertTrue(job.origin.endswith(self.QUEUE))
		for _ in range(40):
			if frappe.cache.get(f"huf-it:{key}"):
				return
			time.sleep(0.5)
		self.fail("job was not processed by the dedicated worker")
