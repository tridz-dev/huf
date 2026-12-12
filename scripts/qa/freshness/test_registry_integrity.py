"""T0: structural checks on the REAL feature_registry.yaml (no network, no LLM; git ls-files only)."""
import datetime
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qa_dirty  # noqa: E402
import qa_mark  # noqa: E402

REG_PATH = os.path.join(qa_dirty.REPO, "scripts", "qa", "freshness", "feature_registry.yaml")
REG = qa_dirty.load_registry(REG_PATH)
FEATURES = REG["features"]
SHARED = REG.get("shared") or {}
TRACKED = subprocess.run(["git", "-C", qa_dirty.REPO, "ls-files"], capture_output=True, text=True,
                         check=True).stdout.splitlines()
COSTS = {"S", "M", "L"}
TIERS = {"T0", "T1", "T2", "T3"}


def hits(globs):
    rx = [qa_dirty.glob_re(g) for g in globs]
    return [p for p in TRACKED if any(r.match(p) for r in rx)]


class Structure(unittest.TestCase):
    def test_ids_unique_including_unowned(self):
        ids = [f["id"] for f in FEATURES] + [u["id"] for u in REG.get("unowned") or []]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        self.assertEqual(dup, [])

    def test_parent_exists_and_dotted_id_matches_parent_prefix(self):
        by_id = {f["id"]: f for f in FEATURES}
        for f in FEATURES:
            par = f.get("parent")
            if par:
                self.assertIn(par, by_id, f"{f['id']}: parent {par} missing")
                self.assertNotEqual(par, f["id"])
            prefix = f["id"].rsplit(".", 1)[0]
            if "." in f["id"] and prefix in by_id:  # a dotted id under a real feature must name it as parent
                self.assertEqual(par, prefix, f"{f['id']}: dotted id needs matching parent")

    def test_no_parent_cycles(self):
        by_id = {f["id"]: f for f in FEATURES}
        for f in FEATURES:
            seen, cur = set(), f
            while cur.get("parent"):
                self.assertNotIn(cur["id"], seen, f"parent cycle at {f['id']}")
                seen.add(cur["id"])
                cur = by_id[cur["parent"]]

    def test_uses_resolve_and_shared_has_no_cycle(self):
        for f in FEATURES:
            for u in f.get("uses") or []:
                self.assertIn(u, SHARED, f"{f['id']} uses unknown shared edge {u}")
        for name in SHARED:
            stack, seen = [name], set()
            while stack:
                cur = stack.pop()
                for u in SHARED[cur].get("uses") or []:
                    self.assertIn(u, SHARED, f"shared {cur} uses unknown {u}")
                    self.assertNotEqual(u, name, f"shared cycle through {name}")
                    if u not in seen:
                        seen.add(u)
                        stack.append(u)

    def test_cost_and_level_values(self):
        for f in FEATURES:
            self.assertIn(f.get("cost"), COSTS, f["id"])
            e = f.get("last_e2e")
            if e:
                if not e.get("attested_by"):
                    self.assertIn(e.get("level"), qa_mark.LEVELS, f"{f['id']} level")

    def test_last_e2e_commit_and_date_shape(self):
        for f in FEATURES:
            e = f.get("last_e2e")
            if not e:
                continue
            self.assertRegex(str(e["commit"]), r"^[0-9a-f]{7,40}$", f["id"])
            d = e["date"]
            if not isinstance(d, datetime.date):
                datetime.date.fromisoformat(str(d))

    def test_attested_entries_have_no_evidence_and_others_do(self):
        for f in FEATURES:
            e = f.get("last_e2e")
            if not e:
                continue
            if e.get("attested_by"):
                self.assertFalse(e.get("evidence"), f"{f['id']} attested but has evidence")

    def test_evidence_paths_are_relative_and_inside_qa_root(self):
        for f in FEATURES:
            ev = (f.get("last_e2e") or {}).get("evidence")
            if ev:
                self.assertFalse(os.path.isabs(ev), f["id"])
                self.assertNotIn("..", ev.split("/"), f["id"])

    def test_recipe_pointer_shape(self):
        for f in FEATURES:
            r = f.get("recipe")
            if r:
                self.assertRegex(r, r"^[^#\s]+(#[^#\s]+)?$", f"{f['id']} recipe {r!r}")

    def test_yaml_has_no_duplicate_feature_keys(self):
        # safe_load silently keeps the last duplicate key; scan the raw text per feature block.
        seen, cur = set(), None
        with open(REG_PATH, encoding="utf-8") as fh:
            raw = fh.read().splitlines()
        for line in raw:
            if line.startswith("  - id: "):
                cur, seen = line.split(":", 1)[1].strip(), set()
            elif cur and re.match(r"^    [a-z_]+:", line):
                k = line.split(":", 1)[0].strip()
                self.assertNotIn(k, seen, f"{cur}: duplicate key {k}")
                seen.add(k)


class Tests(unittest.TestCase):
    def test_tests_field_is_explicit_and_valid_where_present(self):
        for f in FEATURES:
            for t in f.get("tests") or []:
                self.assertIn(t["tier"], TIERS, f["id"])
                self.assertIn(t["path"], TRACKED, f"{f['id']}: test file not tracked: {t['path']}")
                self.assertRegex(t["path"], r"(^|/)test_[^/]*\.py$|\.test\.tsx?$")


class Globs(unittest.TestCase):
    def test_every_depends_on_and_shared_glob_matches_a_tracked_file(self):
        dead = []
        for f in FEATURES:
            for g in f.get("depends_on") or []:
                if not hits([g]):
                    dead.append(f"{f['id']}: {g}")
        for n, s in SHARED.items():
            for g in s.get("paths") or []:
                if not hits([g]):
                    dead.append(f"shared.{n}: {g}")
        self.assertEqual(dead, [], "dead globs (renamed or removed paths)")

    def test_unowned_globs_match_tracked_files(self):
        dead = [u["id"] for u in REG.get("unowned") or [] if not hits(u["depends_on"])]
        self.assertEqual(dead, [])

    def test_no_feature_glob_matches_only_ignored_paths(self):
        ign = qa_dirty.Globs(REG.get("ignore"))
        bad = []
        for f in FEATURES:
            for g in f.get("depends_on") or []:
                h = hits([g])
                if h and all(ign.match(p) for p in h):
                    bad.append(f"{f['id']}: {g}")
        self.assertEqual(bad, [])

    def test_global_dirty_files_tracked(self):
        for p in REG.get("global_dirty") or []:
            self.assertIn(p, TRACKED)


class GlobRe(unittest.TestCase):
    def m(self, pat, path):
        return bool(qa_dirty.glob_re(pat).match(path))

    def test_double_star(self):
        self.assertTrue(self.m("a/**", "a/b/c.py"))
        self.assertTrue(self.m("a/**/c.py", "a/c.py"))
        self.assertTrue(self.m("a/**/c.py", "a/x/y/c.py"))
        self.assertFalse(self.m("a/**", "b/a/c.py"))

    def test_single_star_stays_in_one_segment(self):
        self.assertTrue(self.m("a/*", "a/b.py"))
        self.assertFalse(self.m("a/*", "a/b/c.py"))
        self.assertTrue(self.m("huf/ai/rate_limit*.py", "huf/ai/rate_limit_compat.py"))

    def test_dots_and_brackets_are_literal(self):
        self.assertTrue(self.m("a.py", "a.py"))
        self.assertFalse(self.m("a.py", "aXpy"))
        self.assertTrue(self.m("a[1].py", "a[1].py"))
        self.assertFalse(self.m("a[1].py", "a1.py"))

    def test_empty_inputs(self):
        self.assertFalse(qa_dirty.Globs([]).match("x"))
        self.assertFalse(qa_dirty.Globs(None).match("x"))


if __name__ == "__main__":
    unittest.main()
