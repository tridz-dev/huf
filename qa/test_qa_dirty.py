import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qa_dirty  # noqa: E402
import qa_mark  # noqa: E402


def run(repo, *a):
    subprocess.run(["git", "-C", repo] + list(a), check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def write(repo, path, text):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as fh:
        fh.write(text)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        run(self.repo, "init", "-q")
        body = "line\n" * 40
        write(self.repo, "app/feat/a.py", body)
        write(self.repo, "app/feat/b.py", body + "b\n")
        write(self.repo, "app/shared/core.py", "x\n")
        write(self.repo, "app/other/o.py", "o\n")
        write(self.repo, "docs/x.md", "d\n")
        self.commit("base")
        self.base = self.rev()
        self.reg = {
            "ignore": ["docs/**", "**/*.md", "**/tests/**"],
            "global_dirty": ["hooks.py"],
            "shared": {"core": {"paths": ["app/shared/**"]}},
            "features": [
                {"id": "feat", "depends_on": ["app/feat/**"], "uses": ["core"],
                 "last_e2e": {"commit": self.base}},
                {"id": "lone", "depends_on": ["app/other/**"],
                 "last_e2e": {"commit": self.base}},
                {"id": "fresh", "depends_on": ["app/zzz/**"], "last_e2e": None},
            ],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, msg):
        run(self.repo, "add", "-A")
        run(self.repo, "commit", "-qm", msg)

    def rev(self):
        return subprocess.run(["git", "-C", self.repo, "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True).stdout.strip()

    def classes(self):
        res, unc = qa_dirty.analyze(self.reg, self.repo)
        return {k: v["class"] for k, v in res.items()}, unc


class Tests(Base):
    def test_no_change_clean_and_never(self):
        c, unc = self.classes()
        self.assertEqual(c, {"feat": "clean", "lone": "clean", "fresh": "never-tested"})
        self.assertEqual(unc, [])

    def test_docs_and_tests_only_is_clean(self):
        write(self.repo, "docs/x.md", "changed\n")
        write(self.repo, "app/feat/tests/test_a.py", "t\n")
        self.commit("docs")
        c, unc = self.classes()
        self.assertEqual(c["feat"], "clean")
        self.assertEqual(unc, [])

    def test_own_change_is_dirty(self):
        write(self.repo, "app/feat/a.py", "new\n")
        self.commit("edit")
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("dirty", "clean"))

    def test_shared_edge_is_smoke_for_users_only(self):
        write(self.repo, "app/shared/core.py", "y\n")
        self.commit("shared")
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("smoke", "clean"))

    def test_pure_rename_is_smoke_and_both_paths_seen(self):
        run(self.repo, "mv", "app/feat/a.py", "app/feat/a2.py")
        self.commit("mv")
        c, unc = self.classes()
        self.assertEqual(c["feat"], "smoke")
        self.assertEqual(unc, [])

    def test_rename_across_features_touches_both(self):
        run(self.repo, "mv", "app/feat/a.py", "app/other/a.py")
        self.commit("mv")
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("smoke", "smoke"))

    def test_rename_with_edit_is_dirty(self):
        run(self.repo, "mv", "app/feat/b.py", "app/feat/b2.py")
        write(self.repo, "app/feat/b2.py", "totally different\n" * 30)
        self.commit("mv+edit")
        c, _ = self.classes()
        self.assertEqual(c["feat"], "dirty")

    def test_deletion_is_dirty(self):
        run(self.repo, "rm", "-q", "app/feat/a.py")
        self.commit("rm")
        c, _ = self.classes()
        self.assertEqual(c["feat"], "dirty")

    def test_transitive_shared_edge(self):
        self.reg["shared"] = {"core": {"paths": ["app/nothing/**"], "uses": ["deep"]},
                              "deep": {"paths": ["app/shared/**"]}}
        write(self.repo, "app/shared/core.py", "z\n")
        self.commit("deep")
        c, _ = self.classes()
        self.assertEqual(c["feat"], "smoke")

    def test_uncovered_file_fails(self):
        write(self.repo, "app/new/thing.py", "n\n")
        self.commit("new")
        c, unc = self.classes()
        self.assertEqual(unc, ["app/new/thing.py"])
        path = os.path.join(self.repo, "reg.json")
        import json
        with open(path, "w") as fh:
            json.dump(self.reg, fh)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa_dirty.main(["--repo", self.repo, "--registry", path]), 2)

    def test_global_dirty_full_rerun(self):
        write(self.repo, "hooks.py", "h\n")
        self.commit("hooks")
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("full-rerun", "full-rerun"))

    def test_dirty_child_dirties_parent_and_parent_smokes_child(self):
        self.reg["features"] += [
            {"id": "feat.kid", "parent": "feat", "depends_on": ["app/kid/**"],
             "last_e2e": {"commit": self.base}}]
        write(self.repo, "app/kid/k.py", "k\n")
        self.commit("kid")
        c, _ = self.classes()
        self.assertEqual((c["feat.kid"], c["feat"]), ("dirty", "dirty"))
        write(self.repo, "app/feat/a.py", "again\n")
        self.commit("parent")
        c, _ = self.classes()
        self.assertEqual(c["feat"], "dirty")

    def test_missing_base_is_never_tested(self):
        self.reg["features"][0]["last_e2e"] = {"commit": "deadbeef"}
        c, _ = self.classes()
        self.assertEqual(c["feat"], "never-tested")


class MarkTests(Base):
    def test_refuses_missing_and_empty_evidence(self):
        with self.assertRaises(SystemExit):
            qa_mark.mark(self.reg, ["feat"], self.base, "r", os.path.join(self.repo, "nope"), [], "d", self.repo)
        os.makedirs(os.path.join(self.repo, "ev"))
        with self.assertRaises(SystemExit):
            qa_mark.mark(self.reg, ["feat"], self.base, "r", os.path.join(self.repo, "ev"), [], "d", self.repo)
        write(self.repo, "ev/empty.txt", "")
        with self.assertRaises(SystemExit):
            qa_mark.mark(self.reg, ["feat"], self.base, "r", os.path.join(self.repo, "ev"), [], "d", self.repo)

    def test_records_with_evidence(self):
        write(self.repo, "ev/log.txt", "ok\n")
        qa_mark.mark(self.reg, ["fresh"], self.base, "r1", os.path.join(self.repo, "ev"), ["g"], "2026-01-01", self.repo)
        self.assertEqual(self.reg["features"][2]["last_e2e"]["run"], "r1")
        c, _ = self.classes()
        self.assertEqual(c["fresh"], "clean")


if __name__ == "__main__":
    unittest.main()
