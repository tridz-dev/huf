"""Code-exec sandbox limits: wall timeout, output cap, workspace path traversal, env, no-FS mode."""

import os

import pytest

from huf.ai.tools import execution_sandbox as sb

from ._sandbox import run


@pytest.fixture
def dirs(tmp_path):
	ws, out = tmp_path / "ws", tmp_path / "outside"
	ws.mkdir()
	out.mkdir()
	return str(ws), str(out)


class TestLimits:
	def test_wall_timeout_kills_busy_loop(self):
		res = run("while True:\n\tpass\n", max_wall_time_s=2)
		assert res.exit_status in ("Timeout", "Killed") and res.limits_hit
		assert res.wall_s < 15

	def test_cpu_limit_kills_busy_loop(self):
		res = run("while True:\n\tpass\n", max_cpu_seconds=1, max_wall_time_s=15)
		assert res.exit_status in ("Killed", "Timeout") and res.limits_hit

	def test_stdout_is_capped(self):
		res = run("for i in range(200000):\n\tprint('x' * 100)\n", max_output_bytes=4096)
		assert res.output_bytes <= 4096 + 1024 and len(res.stdout) <= 4096 + 1024
		assert res.limits_hit or res.output_truncated

	def test_exception_reports_error_not_crash(self):
		res = run("raise ValueError('boom')\n")
		assert res.exit_status == "Error" and "boom" in res.stderr and not res.limits_hit

	def test_syntax_error_reported(self):
		res = run("def (:\n")
		assert res.exit_status == "Error" and "SyntaxError" in res.stderr

	def test_ok_run_has_clean_result(self):
		res = run("print(sum(range(10)))\n")
		assert (res.exit_status, res.stdout.strip(), res.limits_hit) == ("Ok", "45", False)


class TestWorkspaceTraversal:
	@pytest.mark.parametrize("path", ["../escape.txt", "/tmp/huf_abs_escape.txt", "sub/dir.txt", "..", "./../escape.txt"])
	def test_write_outside_workspace_denied(self, dirs, path):
		ws, out = dirs
		res = run(f"f = open({path!r}, 'w')\nf.write('x')\nf.close()\nprint('WROTE')\n", scratch_dir=ws)
		assert res.exit_status == "Error" and "WROTE" not in res.stdout
		assert os.listdir(out) == [] and not os.path.exists(os.path.join(os.path.dirname(ws), "escape.txt"))

	def test_read_of_outside_file_denied(self, dirs):
		ws, out = dirs
		secret = os.path.join(out, "secret.txt")
		with open(secret, "w") as fh:
			fh.write("TOPSECRET")
		res = run(f"print(open({secret!r}).read())\n", scratch_dir=ws)
		assert "TOPSECRET" not in res.stdout and res.exit_status == "Error"

	def test_symlink_in_workspace_not_followed(self, dirs):
		ws, out = dirs
		secret = os.path.join(out, "secret.txt")
		with open(secret, "w") as fh:
			fh.write("TOPSECRET")
		os.symlink(secret, os.path.join(ws, "link.txt"))
		res = run("print(open('link.txt').read())\n", scratch_dir=ws)
		assert "TOPSECRET" not in res.stdout and res.exit_status == "Error"

	def test_write_inside_workspace_is_flat_and_visible(self, dirs):
		ws, _ = dirs
		res = run("f = open('report.txt', 'w')\nf.write('hi')\nf.close()\n", scratch_dir=ws)
		assert res.exit_status == "Ok" and open(os.path.join(ws, "report.txt")).read() == "hi"
		assert "payload.json" not in os.listdir(ws)

	def test_no_filesystem_policy_has_no_open(self):
		res = run("f = open('x.txt', 'w')\nprint('OPENED')\n", scratch_dir=None)
		assert res.exit_status == "Error" and "OPENED" not in res.stdout

	def test_file_count_cap_enforced_in_child(self, dirs):
		ws, _ = dirs
		for i in range(sb.MAX_SHARED_DIR_FILES):
			open(os.path.join(ws, f"f{i}.txt"), "w").close()
		res = run("f = open('one_more.txt', 'w')\nprint('OPENED')\n", scratch_dir=ws)
		assert res.exit_status == "Error" and "OPENED" not in res.stdout
		assert len(os.listdir(ws)) == sb.MAX_SHARED_DIR_FILES

	@pytest.mark.parametrize("mode", ["rw", "r+b+", "", "Z", "rbt"])
	def test_exotic_open_modes_rejected(self, dirs, mode):
		ws, _ = dirs
		res = run(f"f = open('a.txt', {mode!r})\nprint('OPENED')\n", scratch_dir=ws)
		assert res.exit_status == "Error" and "OPENED" not in res.stdout


class TestChildEnvironment:
	def test_secrets_not_inherited(self, monkeypatch):
		for key in ("AWS_SECRET_ACCESS_KEY", "DATABASE_URL", "REDIS_CACHE", "FRAPPE_ENCRYPTION_KEY"):
			monkeypatch.setenv(key, "leak")
		env = sb._sanitize_child_env(home="/nonexistent-home")
		assert not {"AWS_SECRET_ACCESS_KEY", "DATABASE_URL", "REDIS_CACHE", "FRAPPE_ENCRYPTION_KEY"} & set(env)
		assert env["HOME"] == "/nonexistent-home" and env["PYTHONNOUSERSITE"] == "1"

	def test_only_allowlisted_names_pass(self, monkeypatch):
		monkeypatch.setenv("PATH", "/bin")
		monkeypatch.setenv("LANG", "C")
		monkeypatch.setenv("SOME_TOKEN", "x")
		env = sb._sanitize_child_env()
		assert env["PATH"] == "/bin" and env["LANG"] == "C" and "SOME_TOKEN" not in env
