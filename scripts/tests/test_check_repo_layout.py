"""T0: check_repo_layout.main() with explicit paths, plus the guard run against the real tracked tree."""
import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_repo_layout as crl  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def run(paths):
    out = io.StringIO()
    with mock.patch.object(sys, "argv", ["check_repo_layout.py", *paths]), contextlib.redirect_stdout(out):
        rc = crl.main()
    return rc, out.getvalue()


class ExplicitPaths(unittest.TestCase):
    def test_normal_product_paths_pass(self):
        rc, out = run(["huf/ai/x.py", "scripts/qa/freshness/qa_dirty.py", "frontend/src/a.tsx", "README.md", "docs/a.md"])
        self.assertEqual((rc, out), (0, ""))

    def test_no_args_falls_back_to_git_ls_files(self):
        # no args -> checks `git ls-files` of the cwd repo
        with mock.patch.object(sys, "argv", ["x"]), mock.patch.object(crl.subprocess, "check_output",
                                                                      return_value="huf/a.py\nscripts/b.py\n"):
            self.assertEqual(crl.main(), 0)

    def test_workspace_top_levels_rejected_and_named(self):
        for p in ("qa/qa_dirty.py", "Tracks/T1/x.md", "workspace/notes.md", "tmp/x"):
            rc, out = run([p])
            self.assertEqual(rc, 1, p)
            self.assertIn(p, out)
            self.assertIn("not allowed", out)

    def test_unknown_dotfile_top_level_rejected(self):
        rc, out = run([".secret.env"])
        self.assertEqual(rc, 1)
        self.assertIn(".secret.env", out)

    def test_forbidden_patterns_rejected_under_allowed_top_level(self):
        for p in ("docs/PLAN.md", "scripts/CONTEXT.md", "huf/FINDINGS_x.md", "scripts/run.log", "huf/live.env",
                  "huf/ai/__pycache__/a.cpython.pyc", "scripts/x.pyc", "docs/SWARM_STATE.json",
                  "docs/progress/day1.md", "docs/OPUS_REVIEW.md", "docs/ACTION_LIST.md",
                  "scripts/findings/a.txt", "docs/SALVAGE_notes.md", "docs/x-todo.md", "docs/a_TODO.md",
                  "scripts/Tracks/a"):
            rc, out = run([p])
            self.assertEqual(rc, 1, p)
            self.assertIn("working file", out)
            self.assertIn(p, out)

    def test_frontend_is_exempt_from_forbidden_patterns(self):
        rc, _ = run(["frontend/src/PLAN.md", "frontend/docs/CONTEXT.md", "frontend/build.log"])
        self.assertEqual(rc, 0)

    def test_frontend_prefix_must_be_top_level(self):
        rc, _ = run(["docs/frontend/PLAN.md"])
        self.assertEqual(rc, 1)

    def test_freshness_tooling_location_accepted_old_qa_rejected(self):
        self.assertEqual(run(["scripts/qa/freshness/feature_registry.yaml", "scripts/qa/freshness/test_qa_dirty.py"])[0], 0)
        self.assertEqual(run(["qa/feature_registry.yaml"])[0], 1)

    def test_all_offenders_listed_in_one_run(self):
        rc, out = run(["qa/a", "docs/PLAN.md", "huf/ok.py"])
        self.assertEqual(rc, 1)
        self.assertIn("qa/a", out)
        self.assertIn("docs/PLAN.md", out)
        self.assertNotIn("huf/ok.py", out)


class RealTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracked = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True,
                                     check=True).stdout.splitlines()

    def test_tracked_tree_passes_the_guard(self):
        rc, out = run(self.tracked)
        self.assertEqual(rc, 0, out)

    def test_allowlist_has_no_stale_entries(self):
        tops = {p.split("/", 1)[0] for p in self.tracked}
        self.assertEqual(sorted(crl.ALLOWED_TOP_LEVEL - tops), [])


if __name__ == "__main__":
    unittest.main()
