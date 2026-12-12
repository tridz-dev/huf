import base64
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from huf_runner.ops import Executor
from huf_runner.ops import schema as S
from huf_runner.ops.browser import check_url

CORE_OPS = Path(__file__).resolve().parents[3] / "huf" / "ai" / "runtime" / "core" / "ops.py"


class OpsBase(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		self.root = Path(self.tmp.name, "ws")
		self.root.mkdir()
		self.outside = Path(self.tmp.name, "secret.txt")
		self.outside.write_text("TOPSECRET")
		self.ex = Executor(str(self.root))


class TestSchemaSync(unittest.TestCase):
	def test_mirror_matches_core_ops(self):
		spec = importlib.util.spec_from_file_location("core_ops", CORE_OPS)
		core = importlib.util.module_from_spec(spec)
		sys.modules["core_ops"] = core
		spec.loader.exec_module(core)
		self.assertEqual(S.IMPLEMENTED_OPS, core.HEADLESS_IMPLEMENTED_OPS)
		self.assertEqual(S.DEFERRED_OPS, core.HEADLESS_DEFERRED_OPS)
		self.assertTrue(S.UNTRUSTED_OPS <= core.UNTRUSTED_OPS | {"browser.screenshot"})
		self.assertFalse(S.IMPLEMENTED_OPS & S.DEFERRED_OPS)
		self.assertEqual(S.UNTRUSTED_NOTE, core.__dict__.get("UNTRUSTED_NOTE", S.UNTRUSTED_NOTE))

	def test_describe_lists_every_op(self):
		with tempfile.TemporaryDirectory() as d:
			desc = Executor(d).describe()
		self.assertEqual(set(desc["implemented"]) | set(desc["deferred"]), S.IMPLEMENTED_OPS | S.DEFERRED_OPS)


class TestFsConfinement(OpsBase):
	def test_read_inside_and_untrusted_marking(self):
		(self.root / "a.txt").write_text("hello")
		r = self.ex.run("fs.read", {"path": "a.txt"})
		self.assertTrue(r["ok"])
		self.assertEqual(r["result"]["content"], "hello")
		self.assertTrue(r["untrusted"])

	def test_escapes_refused(self):
		for p in ("../secret.txt", "/etc/passwd", "~/x", "a/../../secret.txt"):
			r = self.ex.run("fs.read", {"path": p})
			self.assertFalse(r["ok"], p)
			self.assertEqual(r["error"], "outside_workspace", p)

	def test_symlink_escape_refused(self):
		os.symlink(self.outside, self.root / "link")
		os.symlink(self.outside.parent, self.root / "dirlink")
		for op, params in (
			("fs.read", {"path": "link"}),
			("fs.write", {"path": "link", "content": "x"}),
			("fs.read", {"path": "dirlink/secret.txt"}),
			("fs.write", {"path": "dirlink/new.txt", "content": "x"}),
		):
			self.assertEqual(self.ex.run(op, params)["error"], "outside_workspace", (op, params))
		self.assertEqual(self.outside.read_text(), "TOPSECRET")
		self.assertFalse((self.outside.parent / "new.txt").exists())

	def test_write_edit_mkdir_move_trash_list_search(self):
		self.assertTrue(self.ex.run("fs.write", {"path": "d/a.txt", "content": "one two"})["ok"])
		self.assertTrue(self.ex.run("fs.edit", {"path": "d/a.txt", "old": "two", "new": "2"})["ok"])
		self.assertEqual((self.root / "d/a.txt").read_text(), "one 2")
		self.assertEqual(
			self.ex.run("fs.edit", {"path": "d/a.txt", "old": "zzz", "new": "y"})["error"], "no_unique_match"
		)
		self.assertTrue(self.ex.run("fs.mkdir", {"path": "e/f"})["ok"])
		self.assertTrue(self.ex.run("fs.move", {"src": "d/a.txt", "dst": "e/b.txt"})["ok"])
		names = [e["name"] for e in self.ex.run("fs.list", {"path": "e"})["result"]["entries"]]
		self.assertEqual(names, ["b.txt", "f"])
		hits = self.ex.run("fs.search", {"pattern": "one"})["result"]["matches"]
		self.assertEqual(hits[0]["path"], "e/b.txt")
		t = self.ex.run("fs.trash", {"path": "e/b.txt"})
		self.assertTrue(t["ok"])
		self.assertFalse((self.root / "e/b.txt").exists())
		self.assertTrue((self.root / t["result"]["trashed"]).exists())

	def test_limits(self):
		big = "x" * (S.MAX_WRITE_BYTES + 1)
		self.assertEqual(self.ex.run("fs.write", {"path": "b", "content": big})["error"], "too_large")
		self.assertEqual(self.ex.run("fs.trash", {"path": "."})["error"], "invalid_path")
		self.assertEqual(self.ex.run("fs.read", {"path": 5})["error"], "invalid_path")

	def test_unknown_and_deferred_ops(self):
		self.assertEqual(self.ex.run("nope", {})["error"], "unknown_op")
		for op in S.DEFERRED_OPS:
			self.assertEqual(self.ex.run(op, {})["error"], "deferred")

	def test_bad_workspace(self):
		with self.assertRaises(ValueError):
			Executor("/nonexistent/dir/xyz")


class TestExec(OpsBase):
	def test_run_in_workspace(self):
		r = self.ex.run("exec.run", {"command": "pwd"})
		self.assertTrue(r["ok"])
		self.assertEqual(r["result"]["stdout"].strip(), str(self.root.resolve()))
		self.assertEqual(r["result"]["exit_code"], 0)
		self.assertTrue(r["untrusted"])

	def test_no_shell_interpretation(self):
		r = self.ex.run("exec.run", {"command": "echo hi; touch pwned"})
		self.assertTrue(r["ok"])
		self.assertFalse((self.root / "pwned").exists())

	def test_cwd_escape_and_env_scrub(self):
		self.assertEqual(
			self.ex.run("exec.run", {"command": "ls", "cwd": ".."})["error"], "outside_workspace"
		)
		with patch.dict(os.environ, {"HUF_RUNNER_TOKEN": "sekret"}):
			r = self.ex.run("exec.run", {"argv": ["env"]})
		self.assertNotIn("sekret", r["result"]["stdout"])

	def test_timeout_missing_and_bad_params(self):
		self.assertEqual(self.ex.run("exec.run", {"command": "sleep 5", "timeout_s": 1})["error"], "timeout")
		self.assertEqual(self.ex.run("exec.run", {"command": "no-such-prog-xyz"})["error"], "not_found")
		self.assertEqual(self.ex.run("exec.run", {})["error"], "invalid_params")

	def test_output_truncated(self):
		r = self.ex.run("exec.run", {"argv": [sys.executable, "-c", "print('a'*200000)"]})
		self.assertTrue(r["result"]["truncated"])
		self.assertLessEqual(len(r["result"]["stdout"]), S.MAX_OUTPUT_BYTES)


class TestArtifacts(OpsBase):
	def test_round_trip_hash_equal(self):
		payload = os.urandom(5000)
		(self.root / "in.bin").write_bytes(payload)
		up = self.ex.run("artifact.upload", {"path": "in.bin"})["result"]
		self.assertEqual(up["sha256"], hashlib.sha256(payload).hexdigest())
		other = Executor(tempfile.mkdtemp())
		down = other.run(
			"artifact.download", {"path": "out/copy.bin", "data_b64": up["data_b64"], "sha256": up["sha256"]}
		)
		self.assertTrue(down["ok"], down)
		got = Path(other.ws.root, "out/copy.bin").read_bytes()
		self.assertEqual(hashlib.sha256(got).hexdigest(), up["sha256"])

	def test_tampered_and_invalid(self):
		data = base64.b64encode(b"abc").decode()
		self.assertEqual(
			self.ex.run("artifact.download", {"path": "x", "data_b64": data, "sha256": "0" * 64})["error"],
			"hash_mismatch",
		)
		self.assertEqual(
			self.ex.run("artifact.download", {"path": "x", "data_b64": "!!", "sha256": "0"})["error"],
			"invalid_params",
		)
		good = hashlib.sha256(b"abc").hexdigest()
		self.assertEqual(
			self.ex.run("artifact.download", {"path": "../x", "data_b64": data, "sha256": good})["error"],
			"outside_workspace",
		)
		self.assertFalse((self.root.parent / "x").exists())

	def test_upload_symlink_escape_and_size(self):
		os.symlink(self.outside, self.root / "l")
		self.assertEqual(self.ex.run("artifact.upload", {"path": "l"})["error"], "outside_workspace")
		(self.root / "big").write_bytes(b"0" * (S.MAX_ARTIFACT_BYTES + 1))
		self.assertEqual(self.ex.run("artifact.upload", {"path": "big"})["error"], "too_large")


class TestBrowserAndMcp(OpsBase):
	def test_url_policy(self):
		for u in (
			"file:///etc/passwd",
			"ftp://x",
			"http://127.0.0.1/",
			"http://169.254.169.254/latest",
			"javascript:1",
		):
			with self.assertRaises(Exception, msg=u):
				check_url(u)
		self.assertEqual(check_url("http://127.0.0.1:8000/", allow_private=True), "http://127.0.0.1:8000/")

	def test_screenshot_blocked_url_and_unavailable(self):
		self.assertEqual(
			self.ex.run("browser.screenshot", {"url": "http://127.0.0.1/"})["error"], "blocked_url"
		)
		ex = Executor(str(self.root), allow_private_urls=True)
		with patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
			self.assertEqual(
				ex.run("browser.screenshot", {"url": "http://127.0.0.1/"})["error"], "unavailable"
			)

	def test_screenshot_with_fake_playwright(self):
		png = b"\x89PNG-fake"

		class Page:
			def goto(self, *a, **k):
				pass

			def screenshot(self, **k):
				return png

		class Browser:
			def new_page(self):
				return Page()

			def close(self):
				pass

		class PW:
			chromium = type("C", (), {"launch": staticmethod(lambda: Browser())})

		class Ctx:
			def __enter__(self):
				return PW()

			def __exit__(self, *a):
				return False

		fake = type(sys)("playwright.sync_api")
		fake.sync_playwright = lambda: Ctx()
		with patch.dict(sys.modules, {"playwright": type(sys)("playwright"), "playwright.sync_api": fake}):
			ex = Executor(str(self.root), allow_private_urls=True)
			r = ex.run("browser.screenshot", {"url": "http://127.0.0.1/", "path": "shots/a.png"})
		self.assertTrue(r["ok"], r)
		self.assertEqual((self.root / "shots/a.png").read_bytes(), png)
		self.assertEqual(r["result"]["sha256"], hashlib.sha256(png).hexdigest())

	def test_mcp_only_configured_servers(self):
		self.assertEqual(
			self.ex.run("mcp.call", {"server": "/bin/sh", "tool": "x"})["error"], "unknown_server"
		)
		script = self.root / "srv.py"
		script.write_text(
			"import sys, json\n"
			"for line in sys.stdin:\n"
			"    m = json.loads(line)\n"
			"    if m.get('id') == 2:\n"
			"        print(json.dumps({'jsonrpc':'2.0','id':2,'result':{'echo': m['params']}}))\n"
		)
		ex = Executor(
			str(self.root),
			mcp_servers={
				"echo": {"command": sys.executable, "args": [str(script)], "path": os.environ["PATH"]}
			},
		)
		r = ex.run("mcp.call", {"server": "echo", "tool": "t", "arguments": {"a": 1}})
		self.assertTrue(r["ok"], r)
		self.assertEqual(r["result"]["echo"], {"name": "t", "arguments": {"a": 1}})
		self.assertTrue(r["untrusted"])


class TestRunnerWiring(unittest.TestCase):
	def test_capabilities_and_cli_flag(self):
		from huf_runner import runner as rn

		from .fakes import FakeApi

		with tempfile.TemporaryDirectory() as d:
			plain = rn.Runner(FakeApi(), concurrency=2)
			self.assertEqual(plain.capabilities(), {"max_concurrency": 2})
			hl = rn.Runner(FakeApi(), concurrency=2, executor=Executor(d))
			caps = hl.capabilities()
			self.assertEqual(caps["executor"], "headless")
			self.assertEqual(set(caps["ops"]), S.IMPLEMENTED_OPS)
			self.assertEqual(rn.parse_args(["--executor", "headless", "--workspace", d]).executor, "headless")

	def test_main_requires_workspace(self):
		from huf_runner import runner as rn

		with (
			patch.dict(os.environ, {"HUF_RUNNER_TOKEN": "a.b"}, clear=False),
			patch.dict(os.environ, {}, clear=False),
		):
			os.environ.pop("HUF_RUNNER_WORKSPACE", None)
			self.assertEqual(rn.main(["--url", "https://x.example", "--executor", "headless"]), 2)

	def test_ops_cli(self):
		from huf_runner.ops import __main__ as cli

		with tempfile.TemporaryDirectory() as d:
			Path(d, "a.txt").write_text("hi")
			import io
			from contextlib import redirect_stdout

			buf = io.StringIO()
			with redirect_stdout(buf):
				rc = cli.main([d, "fs.read", json.dumps({"path": "a.txt"})])
			self.assertEqual(rc, 0)
			self.assertEqual(json.loads(buf.getvalue())["result"]["content"], "hi")
