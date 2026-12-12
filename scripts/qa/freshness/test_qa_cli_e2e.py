"""T0: run qa_dirty.py and qa_mark.py as real subprocesses against a temp git repo and temp registry."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DIRTY = os.path.join(HERE, "qa_dirty.py")
MARK = os.path.join(HERE, "qa_mark.py")
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}

REGISTRY = """version: 1
ignore:
  - "docs/**"
features:
  # keep this comment
  - id: alpha
    cost: S
    depends_on: [app/alpha/**]
    last_e2e: null
  - id: beta
    cost: S
    depends_on: [app/beta/**]
    last_e2e: null
"""


def git(repo, *a):
    return subprocess.run(["git", "-C", repo] + list(a), check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def put(repo, path, text):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", newline="") as fh:
        fh.write(text)


def read(path, **kw):
    with open(path, **kw) as fh:
        return fh.read()


def cli(script, *args, cwd=None):
    return subprocess.run([sys.executable, script, *args], capture_output=True, text=True, cwd=cwd, env=ENV)


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.repo, self.qa, self.other = (os.path.join(t, d) for d in ("repo", "qa", "elsewhere"))
        for d in (self.repo, self.qa, self.other):
            os.makedirs(d)
        git(self.repo, "init", "-q")
        put(self.repo, "app/alpha/a.py", "a\n")
        put(self.repo, "app/beta/b.py", "b\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.reg = os.path.join(t, "reg.yaml")
        put(t, "reg.yaml", REGISTRY)
        put(self.qa, "ev.md", f"run at {self.base[:7]} ok\n")

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, path, text="x\n"):
        put(self.repo, path, text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "c")

    def mark(self, *extra, feats=("alpha",)):
        return cli(MARK, *feats, "--commit", self.base, "--run", "r1", "--evidence", "ev.md", "--level", "unit",
                   "--qa-root", self.qa, "--registry", self.reg, "--repo", self.repo, "--date", "2026-12-01", *extra)

    def dirty(self, *extra, cwd=None):
        return cli(DIRTY, "--registry", self.reg, "--repo", self.repo, *extra, cwd=cwd)

    def feats(self, r):
        return {f["id"]: f for f in json.loads(r.stdout)["features"]}

    def test_never_tested_exits_1_and_json_schema_is_stable(self):
        r = self.dirty("--json")
        self.assertEqual(r.returncode, 1)
        doc = json.loads(r.stdout)
        self.assertEqual(set(doc), {"head", "features", "uncovered", "unowned_changed"})
        self.assertEqual(set(doc["features"][0]), {"id", "base", "class", "files", "smoke_files", "recipe", "smoke",
                                                     "cost", "attested", "level", "partial", "stale", "note"})
        self.assertEqual({f["class"] for f in doc["features"]}, {"never-tested"})

    def test_mark_then_clean_exit_0(self):
        self.assertEqual(self.mark(feats=("alpha", "beta")).returncode, 0)
        r = self.dirty("--json")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual({f["class"] for f in json.loads(r.stdout)["features"]}, {"clean"})

    def test_change_makes_only_owner_dirty_and_docs_stay_clean(self):
        self.mark(feats=("alpha", "beta"))
        self.commit("app/alpha/a.py", "changed\n")
        self.commit("docs/x.md", "doc\n")
        r = self.dirty("--json")
        self.assertEqual(r.returncode, 1)
        f = self.feats(r)
        self.assertEqual((f["alpha"]["class"], f["beta"]["class"]), ("dirty", "clean"))
        self.assertEqual(f["alpha"]["files"], ["app/alpha/a.py"])

    def test_head_flag_limits_range(self):
        self.mark(feats=("alpha", "beta"))
        self.commit("app/alpha/a.py", "changed\n")
        r = self.dirty("--head", self.base)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_strict_exit_2_only_for_uncovered_files(self):
        self.mark(feats=("alpha", "beta"))
        self.assertEqual(self.dirty("--strict").returncode, 0)
        self.commit("stray/new.py")
        self.assertEqual(self.dirty().returncode, 0)
        r = self.dirty("--strict")
        self.assertEqual(r.returncode, 2)
        self.assertIn("stray/new.py", self.dirty("--json").stdout)

    def test_repo_root_resolution_is_independent_of_cwd(self):
        self.mark(feats=("alpha", "beta"))
        self.assertEqual(self.dirty(cwd=self.other).returncode, 0)
        default_repo = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
        r = cli(DIRTY, "--help", cwd=self.other)
        self.assertEqual(r.returncode, 0)
        self.assertTrue(os.path.isdir(os.path.join(default_repo, "scripts", "qa", "freshness")))
        self.assertTrue(os.path.isfile(os.path.join(default_repo, "scripts", "qa", "freshness", "feature_registry.yaml")))

    def test_mark_requires_level_and_rejects_unknown_level(self):
        r = cli(MARK, "alpha", "--commit", self.base, "--run", "r", "--evidence", "ev.md", "--qa-root", self.qa,
                "--registry", self.reg, "--repo", self.repo)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--level", r.stderr)
        r = self.mark("--level", "bogus")
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid choice", r.stderr)

    def test_mark_providers_split_and_full_sha_stored(self):
        self.assertEqual(self.mark("--providers", "g,a,,o", "--partial", "--notes", "n").returncode, 0)
        import yaml
        e = yaml.safe_load(read(self.reg))["features"][0]["last_e2e"]
        self.assertEqual(e["providers"], ["g", "a", "o"])
        self.assertEqual((e["commit"], e["partial"], e["notes"]), (self.base, True, "n"))
        self.assertEqual(len(e["commit"]), 40)

    def test_mark_refusals_exit_nonzero_and_leave_registry_untouched(self):
        before = read(self.reg)
        r = cli(MARK, "alpha", "--commit", self.base, "--run", "r", "--evidence", "missing.md", "--level", "unit",
                "--qa-root", self.qa, "--registry", self.reg, "--repo", self.repo)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refused", r.stderr)
        r = cli(MARK, "nope", "--commit", self.base, "--run", "r", "--evidence", "ev.md", "--level", "unit",
                "--qa-root", self.qa, "--registry", self.reg, "--repo", self.repo)
        self.assertIn("unknown feature ids", r.stderr)
        self.assertEqual(read(self.reg), before)

    def test_remark_prints_what_was_dropped(self):
        self.mark("--partial", "--notes", "first")
        r = self.mark()
        self.assertEqual(r.returncode, 0)
        self.assertIn("dropped", r.stdout)
        self.assertIn("notes: 'first'", r.stdout)

    def test_registry_outside_edited_block_is_preserved_byte_for_byte(self):
        self.mark(feats=("alpha",))
        after = read(self.reg, newline="")
        self.assertTrue(after.endswith("last_e2e: null\n"))  # beta untouched, trailing newline kept
        self.assertIn("# keep this comment", after)
        self.assertEqual(after.split("  - id: beta")[1], REGISTRY.split("  - id: beta")[1])

    def test_crlf_registry_does_not_crash_and_stays_parseable(self):
        with open(self.reg, "w", newline="") as fh:
            fh.write(REGISTRY.replace("\n", "\r\n"))
        r = self.mark(feats=("alpha", "beta"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.dirty("--json").returncode, 0)
        # characterization: the rewrite normalizes CRLF to LF (not byte-preserving for CRLF registries)
        self.assertNotIn("\r", read(self.reg, newline=""))

    def test_shallow_clone_reports_base_missing_as_never_tested(self):
        self.mark(feats=("alpha", "beta"))
        self.commit("app/alpha/a.py", "changed\n")
        shallow = os.path.join(self.tmp.name, "shallow")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + self.repo, shallow], check=True,
                       capture_output=True, env=ENV)
        r = cli(DIRTY, "--registry", self.reg, "--repo", shallow, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual({f["class"] for f in json.loads(r.stdout)["features"]}, {"never-tested"})


if __name__ == "__main__":
    unittest.main()
