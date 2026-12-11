"""Static contract of scripts/rts_huf_bench.sh (plan printed, nothing executed)."""
import os
import subprocess
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "rts_huf_bench.sh")


def plan(*args):
    env = dict(os.environ, RTS_HUF_BENCH_PRINT="1")
    return subprocess.run(["bash", SCRIPT, *args], env=env, check=True,
                          capture_output=True, text=True).stdout


class RtsHufBenchPlan(unittest.TestCase):
    def setUp(self):
        self.out = plan("20261208-r7-x", "bx", "qa/some-branch")

    def test_links_app_before_creating_site(self):
        self.assertLess(self.out.index("link-app bx"), self.out.index("new-site bx"))

    def test_links_the_synced_worktree(self):
        self.assertIn("/wt/20261208-r7-x/qa-some-branch", self.out)

    def test_builds_frontend_before_site(self):
        self.assertLess(self.out.index("yarn build"), self.out.index("new-site"))

    def test_gunicorn_serves_assets(self):
        self.assertIn("application_with_statics", self.out)
        self.assertIn("rts_wsgi:application", self.out)

    def test_restarts_bench_so_socketio_runs(self):
        self.assertIn("start bx", self.out)

    def test_checks_socketio_health(self):
        self.assertIn("socket.io/", self.out)
        self.assertIn("exit 1", self.out)

    def test_branch_is_required(self):
        env = dict(os.environ, RTS_HUF_BENCH_PRINT="1")
        r = subprocess.run(["bash", SCRIPT, "r", "b"], env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("branch", r.stderr)

    def test_values_are_shell_quoted(self):
        out = plan("r", "b'; touch /tmp/pwn; '", "br")
        self.assertNotIn("'b'; touch", out)
        self.assertIn("b\\'", out)

    def test_frontend_rebuilds_when_sources_newer(self):
        self.assertIn("-newer", self.out)

    def test_prints_tunnel_hint(self):
        self.assertIn("ssh -N -L", open(SCRIPT).read())

    def test_script_is_syntactically_valid(self):
        subprocess.run(["bash", "-n", SCRIPT], check=True)


if __name__ == "__main__":
    unittest.main()
