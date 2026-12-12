import contextlib
import json
import io
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qa_dirty  # noqa: E402
import qa_mark  # noqa: E402

PYPROJECT = '''[project]
name = "x"
dependencies = ["{litellm}", "boto3"]

[tool.bench.frappe-dependencies]
frappe = "{frappe}"
'''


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
        write(self.repo, "huf/modules.txt", "Huf\n")
        write(self.repo, "huf/hooks.py", "# hooks\nfoo = 1\nhandlers = [\"huf.ai.feat.run\"]\n")
        write(self.repo, "huf/patches.txt", "huf.patches.v1.old\n")
        write(self.repo, "pyproject.toml", PYPROJECT.format(litellm="litellm>=1", frappe=">=16.0"))
        write(self.repo, "frontend/package.json", json.dumps({"dependencies": {"react": "^18", "zod": "^3"}}))
        self.commit("base")
        self.base = self.rev()
        self.reg = {
            "ignore": ["docs/**", "**/*.md", "**/tests/**"],
            "global_dirty": ["huf/modules.txt"],
            "shared": {"core": {"paths": ["app/shared/**"]}},
            "features": [
                {"id": "feat", "depends_on": ["app/feat/**"], "uses": ["core"], "stack": ["python"],
                 "deps": ["litellm"], "hook_terms": ["huf.ai.feat"], "doctypes": ["Feat Doc"], "patch_globs": ["huf/patches/**/feat_*.py"],
                 "last_e2e": {"commit": self.base}},
                {"id": "lone", "depends_on": ["app/other/**"], "stack": ["frontend"],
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
        res, unc, _un = qa_dirty.analyze(self.reg, self.repo)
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
        with open(path, "w") as fh:
            json.dump(self.reg, fh)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa_dirty.main(["--repo", self.repo, "--registry", path, "--strict"]), 2)
            self.assertEqual(qa_dirty.main(["--repo", self.repo, "--registry", path]), 1)

    def test_global_dirty_full_rerun(self):
        write(self.repo, "huf/modules.txt", "Huf\nOther\n")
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


class ManifestTests(Base):
    def edit(self, path, text, append=False):
        full = os.path.join(self.repo, path)
        old = ""
        if append:
            with open(full) as fh:
                old = fh.read()
        write(self.repo, path, old + text)
        self.commit("m")

    def test_unrelated_patch_is_clean_related_is_dirty(self):
        self.edit("huf/patches.txt", "huf.patches.v1.retire_something\n", append=True)
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("clean", "clean"))
        self.edit("huf/patches.txt", "huf.patches.v1.feat_backfill\n", append=True)
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("dirty", "clean"))

    def test_patch_naming_doctype_and_shared_edge_doctype(self):
        self.edit("huf/patches.txt", "huf.patches.v1.fix_feat_doc_index\n", append=True)
        self.assertEqual(self.classes()[0]["feat"], "dirty")
        self.reg["shared"]["core"]["doctypes"] = ["Core Thing"]
        self.reg["features"][0]["doctypes"] = []
        self.edit("huf/patches.txt", "huf.patches.v1.core_thing_unique\n", append=True)
        self.assertEqual(self.classes()[0]["feat"], "smoke")

    def test_hooks_lines_about_feature_are_dirty(self):
        self.edit("huf/hooks.py", 'more = ["huf.ai.feat.other"]\n', append=True)
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("dirty", "clean"))

    def test_hooks_unrelated_smoke_for_consumers_clean_otherwise(self):
        self.edit("huf/hooks.py", 'more = ["huf.ai.elsewhere.fn"]\n', append=True)
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("smoke", "clean"))

    def test_hooks_comment_only_and_moved_block_are_clean(self):
        self.edit("huf/hooks.py", "# just a comment\n", append=True)
        write(self.repo, "huf/hooks.py", "# hooks\nhandlers = [\"huf.ai.feat.run\"]\nfoo = 1\n")
        self.commit("reorder")
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("clean", "clean"))

    def test_hooks_bulk_edit_is_not_full_rerun(self):
        self.edit("huf/hooks.py", "".join(f'x{i} = "huf.ai.q{i}"\n' for i in range(80)), append=True)
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("smoke", "clean"))
        self.edit("huf/hooks.py", 'y = "huf.ai.feat.z"\n', append=True)
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("dirty", "clean"))

    def test_python_dep_change_smoke_only_where_stack_includes_it(self):
        self.edit("pyproject.toml", PYPROJECT.format(litellm="litellm>=1", frappe=">=16.0").replace("boto3", "boto3>=1.2"))
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("smoke", "clean"))

    def test_named_dep_change_is_full_rerun(self):
        self.edit("pyproject.toml", PYPROJECT.format(litellm="litellm>=1,<2", frappe=">=16.0"))
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("full-rerun", "clean"))

    def test_frappe_pin_is_full_rerun_for_all(self):
        self.edit("pyproject.toml", PYPROJECT.format(litellm="litellm>=1", frappe=">=17.0"))
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("full-rerun", "full-rerun"))

    def test_frontend_dep_change_smoke_for_frontend_stack(self):
        self.edit("frontend/package.json", json.dumps({"dependencies": {"react": "^18", "zod": "^4"}}))
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("clean", "smoke"))
        self.reg["features"][1]["deps"] = ["zod"]
        self.assertEqual(self.classes()[0]["lone"], "full-rerun")

    def test_script_only_manifest_edit_is_clean(self):
        self.edit("frontend/package.json", json.dumps({"scripts": {"a": "b"}, "dependencies": {"react": "^18", "zod": "^3"}}))
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("clean", "clean"))

    def test_unowned_area_is_reported_never_tested_and_strict_fails(self):
        self.reg["unowned"] = [{"id": "unowned.app-new", "depends_on": ["app/new/**"]}]
        write(self.repo, "app/new/t.py", "n\n")
        self.commit("new")
        res, unc, un = qa_dirty.analyze(self.reg, self.repo)
        self.assertEqual((unc, un), ([], ["app/new/t.py"]))
        self.assertEqual(res["unowned.app-new"]["class"], "never-tested")
        path = os.path.join(self.repo, "reg.json")
        with open(path, "w") as fh:
            json.dump(self.reg, fh)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(qa_dirty.main(["--repo", self.repo, "--registry", path, "--strict"]), 2)
        self.assertIn("WARNING", out.getvalue())


class HooksTests(ManifestTests):
    NESTED = (
        'doc_events = {\n    "User": {\n        "on_update": ["huf.ai.zzz.a"],\n    },\n'
        '    "Role": {\n        "on_update": ["huf.ai.zzz.b"],\n    },\n}\n'
    )

    def rebase(self):
        for f in self.reg["features"]:
            if f.get("last_e2e"):
                f["last_e2e"] = {"commit": self.rev()}

    def nested(self):
        write(self.repo, "huf/hooks.py", self.NESTED)
        self.commit("nested")
        self.rebase()

    def test_move_under_same_parent_cancels(self):
        self.nested()
        write(self.repo, "huf/hooks.py", self.NESTED.replace(
            '    "User": {\n        "on_update": ["huf.ai.zzz.a"],\n    },\n', '    "User": {\n        "on_update": ["huf.ai.zzz.a"],\n    },\n\n'))
        self.commit("whitespace")
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("clean", "clean"))

    def test_move_to_other_parent_counts_and_matches_that_doctype(self):
        self.nested()
        self.reg["features"][1]["doctypes"] = ["Role"]
        moved = self.NESTED.replace('        "on_update": ["huf.ai.zzz.a"],\n', "").replace(
            '"Role": {\n', '"Role": {\n        "on_update": ["huf.ai.zzz.a"],\n')
        write(self.repo, "huf/hooks.py", moved)
        self.commit("moved")
        c, _ = self.classes()
        self.assertEqual((c["lone"], c["feat"]), ("dirty", "smoke"))

    def test_move_between_hooks_files_under_same_key_cancels(self):
        self.nested()
        write(self.repo, "huf/hooks.py", "")
        write(self.repo, "huf/hooks_permissions.py", self.NESTED)
        self.commit("split")
        c, _ = self.classes()
        self.assertEqual((c["feat"], c["lone"]), ("clean", "clean"))

    def test_doctype_match_is_case_insensitive_with_spaces(self):
        for text in ('x = {"Feat Doc": {"on_update": ["a.b"]}}', 'x = {"feat doc": {"on_update": ["a.b"]}}',
                     'x = {"FEAT_DOC": ["a.b"]}'):
            write(self.repo, "huf/hooks.py", text + "\n")
            self.commit("t")
            c, _ = self.classes()
            self.assertEqual(c["feat"], "dirty", text)


class RegistryTests(Base):
    def test_ignore_rules_keep_shipped_markdown(self):
        reg = qa_dirty.load_registry(os.path.join(os.path.dirname(__file__), "feature_registry.yaml"))
        ig = qa_dirty.Globs(reg["ignore"])
        for p in ("README.md", "docs/a/b.md", "huf/ai/tests/test_x.py"):
            self.assertTrue(ig.match(p), p)
        for p in ("huf/ai/skills/x/SKILL.md", "huf/ai/voice/huf-voice.md", "huf/api/v1/BACKEND_CONTRACT.md"):
            self.assertFalse(ig.match(p), p)

    def test_child_inherits_stack_and_parent_files_give_smoke(self):
        self.reg["features"].append({"id": "feat.kid", "parent": "feat", "depends_on": ["app/kid/**"],
                                     "last_e2e": {"commit": self.base}})
        self.assertEqual(qa_dirty.resolve(self.reg)["feat.kid"]["stack"], ["python"])
        write(self.repo, "app/feat/a.py", "changed\n")
        self.commit("parent file")
        res, _, _ = qa_dirty.analyze(self.reg, self.repo)
        self.assertEqual(res["feat"]["class"], "dirty")
        self.assertEqual(res["feat.kid"]["class"], "smoke")
        self.assertIn("app/feat/a.py", res["feat.kid"]["smoke_files"])

    def test_shallow_clone_missing_base_is_never_tested(self):
        write(self.repo, "app/feat/a.py", "changed\n")
        self.commit("tip")
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + self.repo, d],
                           check=True, capture_output=True)
            res, _, _ = qa_dirty.analyze(self.reg, d)
        self.assertEqual(res["feat"]["class"], "never-tested")
        self.assertIn("base-missing", res["feat"]["note"])

    def test_stale_warning_for_cost_l_only(self):
        import datetime
        self.reg["features"][0]["cost"] = "L"
        self.reg["features"][0]["last_e2e"]["date"] = "2026-01-01"
        self.reg["features"][1]["last_e2e"]["date"] = "2026-01-01"
        res, _, _ = qa_dirty.analyze(self.reg, self.repo, today=datetime.date(2026, 6, 1))
        self.assertIn("151 days", res["feat"]["stale"])
        self.assertIsNone(res["lone"]["stale"])
        res, _, _ = qa_dirty.analyze(self.reg, self.repo, today=datetime.date(2026, 2, 1))
        self.assertIsNone(res["feat"]["stale"])

    def test_unowned_changes_do_not_fail_default_exit(self):
        self.reg["features"] = [f for f in self.reg["features"] if f["id"] != "fresh"]
        self.reg["unowned"] = [{"id": "unowned.app-new", "depends_on": ["app/new/**"]}]
        write(self.repo, "app/new/t.py", "n\n")
        self.commit("new")
        path = os.path.join(self.repo, "reg.json")
        with open(path, "w") as fh:
            json.dump(self.reg, fh)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa_dirty.main(["--repo", self.repo, "--registry", path]), 0)
            self.assertEqual(qa_dirty.main(["--repo", self.repo, "--registry", path, "--strict"]), 2)


REG_YAML = """# top comment
features:
  # about a
  - id: a
    cost: S   # keep me
    last_e2e: &anch
      commit: 1111111
      date: 2026-01-01
      providers: [g]
    notes: n
  - id: b
    last_e2e: *anch
  - id: c
    last_e2e: null
    notes: c note
  - id: d
    last_e2e:
      <<: *anch
      level: live
"""


class MarkTests(Base):
    def setUp(self):
        super().setUp()
        self.qa = os.path.join(self.repo, "qaroot")
        write(self.repo, "qaroot/ev/log.txt", f"run at {self.base}\n")
        self.reg_path = os.path.join(self.repo, "reg.yaml")
        write(self.repo, "reg.yaml", REG_YAML)

    def mark(self, ids, evidence="ev", **kw):
        argv = ids + ["--commit", self.base, "--run", "r1", "--evidence", evidence, "--qa-root", self.qa,
                      "--registry", self.reg_path, "--repo", self.repo, "--providers", "g,a", "--date", "2026-12-09"] + (["--level", "live"] if "--level" not in ids else [])
        qa_mark.main(argv)

    def test_refuses_missing_empty_and_sha_less_evidence(self):
        with self.assertRaises(SystemExit):
            self.mark(["c"], evidence="nope")
        write(self.repo, "qaroot/empty/e.txt", "")
        with self.assertRaises(SystemExit):
            self.mark(["c"], evidence="empty")
        write(self.repo, "qaroot/other/o.txt", "no sha here\n")
        with self.assertRaisesRegex(SystemExit, "mentions commit"):
            self.mark(["c"], evidence="other")

    def test_refuses_unreachable_commit(self):
        with self.assertRaises(SystemExit):
            qa_mark.check("deadbeef", "ev", self.qa, self.repo)

    def test_stores_full_sha_and_preserves_comments_and_anchors(self):
        self.mark(["c"])
        text = open(self.reg_path).read()
        for keep in ("# top comment", "# about a", "# keep me", "&anch", "*anch", "notes: c note"):
            self.assertIn(keep, text)
        import yaml
        feats = {f["id"]: f for f in yaml.safe_load(text)["features"]}
        full = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(feats["c"]["last_e2e"]["commit"], full)
        self.assertEqual(feats["c"]["last_e2e"]["evidence"], "ev")
        self.assertEqual(feats["c"]["last_e2e"]["providers"], ["g", "a"])
        self.assertEqual(feats["a"]["last_e2e"]["commit"], 1111111)

    def test_marking_alias_holder_works_and_anchor_holder_refused(self):
        with self.assertRaisesRegex(SystemExit, "anchors"):
            self.mark(["a"])
        self.assertIn("1111111", open(self.reg_path).read())
        self.mark(["b", "d"])
        import yaml
        feats = {f["id"]: f for f in yaml.safe_load(open(self.reg_path).read())["features"]}
        self.assertEqual(feats["b"]["last_e2e"]["run"], "r1")
        self.assertEqual(feats["d"]["last_e2e"]["level"], "live")

    def test_level_required_and_validated(self):
        base = ["c", "--commit", self.base, "--run", "r", "--evidence", "ev", "--qa-root", self.qa,
                "--registry", self.reg_path, "--repo", self.repo]
        for extra in ([], ["--level", "bogus"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                qa_mark.main(base + extra)
        qa_mark.main(base + ["--level", "unit"])

    def test_remark_reports_what_is_dropped(self):
        write(self.repo, "reg.yaml", REG_YAML.replace("    notes: c note\n", "").replace(
            "last_e2e: null", "last_e2e:\n      commit: 2222222\n      attested_by: owner\n      partial: true\n      notes: old note"))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.mark(["c"])
        text = out.getvalue()
        for want in ("partial: True", "notes: 'old note'", "attested (owner) -> evidence-backed", "2222222"):
            self.assertIn(want, text)
        self.assertNotIn("attested_by", open(self.reg_path).read())

    def test_partial_and_notes_are_stamped(self):
        self.mark(["c", "--partial", "--notes", "smoke only"])
        text = open(self.reg_path).read()
        self.assertIn("partial: True", text)
        self.assertIn('notes: "smoke only"', text)

    def test_unknown_feature_refused(self):
        with self.assertRaises(SystemExit):
            self.mark(["zzz"])


if __name__ == "__main__":
    unittest.main()
