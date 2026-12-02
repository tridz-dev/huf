# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""T05-PR14: JavaScript ``code.run`` steps (node in the hardened docker_local container).

Unit tests (the JS wrapper and result parsing, the switches and rules) need no Docker. The live tests
(``TestJavaScriptLive``) run real node containers and skip themselves when Docker or the node image is
not available on the host.

Run with:
    bench --site <site> run-tests --app huf --module huf.ai.flow.tests.test_flow_code_node_js
"""

import json
import shutil
import subprocess
import unittest
from unittest.mock import patch

import frappe

from huf.ai.flow import code_node
from huf.ai.flow.tests.test_flow_code_node import CAPS_EDITOR, CodeFlowBase, _code_graph
from huf.ai.runtime.providers import ProviderError
from huf.ai.tools import code_execution as ce
from huf.ai.tools.execution_sandbox import ExecutionResult

JS_PROFILE = "_t05pr14 JS Docker"


def _js_graph(code, profile=JS_PROFILE, inputs=None, on_error=None):
	graph = _code_graph(code, profile=profile, inputs=inputs, on_error=on_error)
	for node in graph["nodes"]:
		if node["type"] == "code.run":
			node["config"]["language"] = "javascript"
	return graph


def _js_profile():
	if not frappe.db.exists("Execution Profile", JS_PROFILE):
		frappe.get_doc(
			{
				"doctype": "Execution Profile",
				"profile_name": JS_PROFILE,
				"approval_mode": "Auto Approve",
				"filesystem_policy": "None",
				"isolation_tier": "Untrusted",
				"provider": "docker_local",
				"max_wall_time_s": 20,
				"max_cpu_seconds": 10,
				"max_memory_mb": 128,
				"max_output_bytes": 65536,
			}
		).insert(ignore_permissions=True)


def _docker_node_ready() -> bool:
	if not shutil.which("docker"):
		return False
	try:
		proc = subprocess.run(  # noqa: S603
			["docker", "image", "inspect", ce.DEFAULT_JS_IMAGE], capture_output=True, timeout=15, check=False
		)
	except (OSError, subprocess.SubprocessError):
		return False
	return proc.returncode == 0


class TestJsProgram(unittest.TestCase):
	"""The wrapper around the step's code (pure)."""

	def test_inputs_are_an_escaped_data_literal(self):
		program = ce.build_js_program("return 1", {"x": '"); process.exit(9); ("'}, "MK:")
		# The hostile string only appears inside a doubly JSON-encoded literal.
		self.assertIn("JSON.parse(", program)
		self.assertNotIn('"); process.exit(9); ("', program)

	def test_split_finds_last_marker(self):
		out, value, found = ce.split_js_output('hello\nMK:{"a": 1}\n', "MK:")
		self.assertEqual((out, value, found), ("hello", {"a": 1}, True))

	def test_split_ignores_earlier_forged_marker(self):
		_out, value, _found = ce.split_js_output("\nMK:1\nmore\nMK:2\n", "MK:")
		self.assertEqual(value, 2)

	def test_split_without_marker(self):
		self.assertEqual(ce.split_js_output("only text", "MK:"), ("only text", None, False))

	def test_split_bad_json(self):
		_out, value, found = ce.split_js_output("x\nMK:{bad", "MK:")
		self.assertEqual((value, found), (None, False))

	@unittest.skipUnless(shutil.which("node"), "node not on the host")
	def test_wrapper_runs_on_host_node(self):
		program = ce.build_js_program(
			"console.log('hi'); result = {n: inputs.n + 1};", {"n": 41, "s": "é \u2028"}, "MK:"
		)
		proc = subprocess.run(
			["node", "--disallow-code-generation-from-strings", "-"],
			input=program,
			capture_output=True,
			text=True,
		)
		self.assertEqual(proc.returncode, 0, proc.stderr)
		self.assertEqual(ce.split_js_output(proc.stdout, "MK:"), ("hi\n", {"n": 42}, True))


class JsSiteConfig(CodeFlowBase):
	"""Base: JavaScript + docker switches on for the test, restored afterwards (no tests of its own)."""

	def setUp(self):
		super().setUp()
		self._js_before = frappe.conf.get("huf_js_execution_enabled")
		self._docker_before = frappe.conf.get("huf_docker_provider_enabled")
		self._allow_before = frappe.conf.get("huf_docker_image_allowlist")
		frappe.conf.huf_js_execution_enabled = 1
		frappe.conf.huf_docker_provider_enabled = 1
		frappe.conf.huf_docker_image_allowlist = [ce.DEFAULT_JS_IMAGE]
		_js_profile()

	def tearDown(self):
		frappe.conf.huf_js_execution_enabled = self._js_before
		frappe.conf.huf_docker_provider_enabled = self._docker_before
		frappe.conf.huf_docker_image_allowlist = self._allow_before
		super().tearDown()


class TestJsRules(JsSiteConfig):
	def test_js_switch_off_by_default(self):
		frappe.conf.huf_js_execution_enabled = None
		self.assertFalse(code_node.js_switch_on())
		self.assertIn("JavaScript", code_node.switch_problem("javascript"))
		self.assertIsNone(code_node.switch_problem("python"))  # Python is unaffected

	def test_publish_refused_when_js_switch_off(self):
		frappe.conf.huf_js_execution_enabled = 0
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._save(_js_graph("return 1"))
		self.assertIn("JavaScript", str(ctx.exception))

	def test_publish_refused_with_local_python_profile(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._save(_js_graph("return 1", profile="Flow Scratch"))
		self.assertIn("docker_local", str(ctx.exception))

	def test_unknown_language_refused(self):
		graph = _js_graph("return 1")
		graph["nodes"][1]["config"]["language"] = "ruby"
		with self.assertRaises(frappe.ValidationError):
			self._save(graph)

	def test_publish_ok_with_docker_profile(self):
		flow_id = self._save(_js_graph("return 1"))
		self.assertEqual(frappe.db.get_value("Flow Definition", flow_id, "status"), "Active")

	def test_python_fingerprint_unchanged(self):
		node = {"id": "c", "type": "code.run", "config": {"code": "x", "profile": "p"}}
		before = code_node.fingerprint(node)
		node["config"]["language"] = "python"
		self.assertEqual(code_node.fingerprint(node), before)
		node["config"]["language"] = "javascript"
		self.assertNotEqual(code_node.fingerprint(node), before)

	def test_edit_needs_execute_capability(self):
		email, _role = self._user([c for c in CAPS_EDITOR])  # no flows.execute_code
		with self.assertRaises(frappe.PermissionError):
			self._save(_js_graph("return 1"), active=False, user=email)

	def test_run_refused_when_switch_turned_off_after_publish(self):
		flow_id = self._save(_js_graph("return 1"))
		frappe.conf.huf_js_execution_enabled = 0
		run = self._run(flow_id)
		self.assertEqual(run.status, "Failed")
		self.assertFalse(self._calls(run))  # nothing dispatched

	def test_run_flow_code_refuses_non_docker_profile(self):
		with self.assertRaises(frappe.ValidationError):
			ce.run_flow_code(
				frappe._dict(name="x"), {"id": "n"}, "return 1", "Flow Scratch", {}, language="javascript"
			)

	def test_status_reports_js(self):
		status = code_node.get_code_flow_status()
		self.assertTrue(status["js_enabled"])
		self.assertIn("javascript", status["languages"])

	def test_run_js_fails_closed(self):
		with self.assertRaises(ProviderError):
			ce._run_js("r1", "return 1", {"provider": "local_python"}, {}, {})
		frappe.conf.huf_js_execution_enabled = 0
		with self.assertRaises(ProviderError):
			ce._run_js("r1", "return 1", {"provider": "docker_local"}, {}, {})

	def test_run_js_refuses_broker_permissions(self):
		with self.assertRaises(ProviderError):
			ce._run_js(
				"r1", "return 1", {"provider": "docker_local", "permissions": [{"capability": "x"}]}, {}, {}
			)

	def test_run_js_maps_result_with_mocked_provider(self):
		captured = {}

		def fake_run(self_, request):
			captured["code"] = request.code
			captured["image"] = request.image
			mk = next(ln for ln in request.code.splitlines() if "__HUF_JS_RESULT__" in ln)
			token = mk[mk.index("__HUF_JS_RESULT__") : mk.index(':"') + 1]
			return ExecutionResult("Ok", f"hi\n{token}{json.dumps({'v': 3})}\n", "", 0, 0.1, None, 10, False)

		with patch("huf.ai.runtime.providers.docker_local.DockerLocalProvider.run", fake_run):
			result = ce._run_js("r1", "return {v: 3}", {"provider": "docker_local"}, {}, {"a": 1})
		self.assertEqual((result.exit_status, result.stdout, result.result), ("Ok", "hi", {"v": 3}))
		self.assertEqual(captured["image"], ce.DEFAULT_JS_IMAGE)

	def test_run_js_missing_result_is_error(self):
		def fake_run(self_, request):
			return ExecutionResult("Ok", "no marker", "", 0, 0.1, None, 9, False)

		with patch("huf.ai.runtime.providers.docker_local.DockerLocalProvider.run", fake_run):
			result = ce._run_js("r1", "process.exit(0)", {"provider": "docker_local"}, {}, {})
		self.assertEqual(result.exit_status, "Error")

	def test_agent_path_never_runs_js(self):
		call = frappe._dict(name="c1", status="Queued")
		call.save = lambda **kw: None
		with (
			patch.object(ce.frappe, "get_doc", return_value=call),
			patch.object(ce, "_approval_blocks", return_value=None),
			patch.object(ce, "_stamp_ended"),
			patch.object(ce, "_run_js") as run_js,
			patch.object(ce.frappe, "log_error"),
		):
			ce._run_job(
				"c1", "1", {"provider": "docker_local", "language": "javascript"}, "Administrator", None, None
			)
		run_js.assert_not_called()
		self.assertEqual(call.status, "Failed")


@unittest.skipUnless(_docker_node_ready(), "docker or the node image is not available")
class TestJavaScriptLive(JsSiteConfig):
	"""End to end on a real bench with real node containers."""

	def test_js_step_returns_result_and_stdout(self):
		flow_id = self._save(
			_js_graph("console.log('hello'); return {sum: inputs.a + inputs.b};", inputs={"a": 2, "b": 3})
		)
		run = self._run(flow_id)
		self.assertEqual(
			run.status,
			"Success",
			(run.as_dict().get("error"), self._outputs(run), [c.exit_status for c in self._calls(run)]),
		)
		out = self._outputs(run)["code"]
		self.assertEqual(out["result"], {"sum": 5})
		self.assertIn("hello", out["stdout"])
		self.assertEqual(len(self._calls(run)), 1)

	def test_js_error_routes_on_error(self):
		flow_id = self._save(_js_graph("throw new Error('boom')", on_error="recover"))
		run = self._run(flow_id)
		self.assertEqual(
			run.status,
			"Success",
			(run.as_dict().get("error"), self._outputs(run), [c.exit_status for c in self._calls(run)]),
		)
		self.assertEqual(self._calls(run)[0].exit_status, "Error")

	def test_js_has_no_network(self):
		code = "try { await fetch('http://1.1.1.1', {signal: AbortSignal.timeout(3000)}); return 'net'; } catch (e) { return 'blocked'; }"
		run = self._run(self._save(_js_graph(code)))
		self.assertEqual(self._outputs(run)["code"]["result"], "blocked")

	def test_js_cannot_write_root_fs(self):
		code = "const fs = require('fs'); try { fs.writeFileSync('/etc/x', 'y'); return 'wrote'; } catch (e) { return 'denied'; }"
		run = self._run(self._save(_js_graph(code)))
		self.assertEqual(self._outputs(run)["code"]["result"], "denied")

	def test_js_timeout(self):
		graph = _js_graph("while (true) {}")
		graph["nodes"][1]["config"]["timeout_s"] = 3
		run = self._run(self._save(graph))
		self.assertEqual(run.status, "Failed")
		self.assertEqual(self._calls(run)[0].exit_status, "Timeout")
