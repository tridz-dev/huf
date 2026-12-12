"""T0: every registry feature maps to explicit, existing, correctly tiered tests; QA module lists stay valid.

The mapping source of truth is the `tests:` list on each feature in feature_registry.yaml
(`{path, tier}`), not an inference from depends_on globs. A feature with nothing deterministic
must say so with `no_unit_tests: true` and a `tests_note`.
"""
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qa_dirty  # noqa: E402

REPO = qa_dirty.REPO
QA = os.path.join(REPO, "scripts", "qa")
FEATURES = qa_dirty.load_registry(os.path.join(QA, "freshness", "feature_registry.yaml"))["features"]
TRACKED = set(subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True,
                             check=True).stdout.splitlines())
# static lints quote DB/config calls as sample code; they never execute them
STATIC_LINTS = {"huf/ai/tests/test_no_unrestored_conf_mutation.py"}
TIERS = ("T0", "T1", "T2", "T3")
DB_MARKERS_SRC = r"IntegrationTestCase|FrappeTestCase|frappe\.get_doc\(|frappe\.db\.|frappe\.new_doc\("
DB_MARKERS = re.compile(DB_MARKERS_SRC)
# T1 also covers tests that patch frappe.db / switch user and so need a bound site, even without a doctype fixture
T1_MARKERS = re.compile(DB_MARKERS_SRC + r"|frappe\.db\b|frappe\.set_user|run_agent_sync|frappe\.local\.session")


def read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return fh.read()


def lines(rel):
    return [l.strip() for l in read(rel).splitlines() if l.strip() and not l.lstrip().startswith("#")]


class FeatureTests(unittest.TestCase):
    def test_every_feature_declares_tests_or_opts_out_with_a_note(self):
        gap = []
        for f in FEATURES:
            if f.get("no_unit_tests"):
                if not f.get("tests_note"):
                    gap.append(f"{f['id']}: no_unit_tests without tests_note")
            elif not f.get("tests"):
                gap.append(f"{f['id']}: no tests: list")
        self.assertEqual(gap, [], "features with no deterministic test mapping")

    def test_declared_tests_exist_have_valid_tier_and_no_duplicates(self):
        for f in FEATURES:
            paths = [t["path"] for t in f.get("tests") or []]
            self.assertEqual(len(paths), len(set(paths)), f"{f['id']}: duplicate tests")
            for t in f.get("tests") or []:
                self.assertIn(t["tier"], TIERS, f"{f['id']}: {t}")
                self.assertIn(t["path"], TRACKED, f"{f['id']}: {t['path']} is not a tracked file")

    def test_t0_python_tests_do_not_touch_the_database(self):
        bad = [f"{f['id']}: {t['path']}" for f in FEATURES for t in f.get("tests") or []
               if t["tier"] == "T0" and t["path"].endswith(".py") and t["path"] not in STATIC_LINTS and DB_MARKERS.search(read(t["path"]))]
        self.assertEqual(bad, [], "tier T0 means no DB; relabel as T1")

    def test_t1_python_tests_actually_use_the_framework(self):
        bad = [f"{f['id']}: {t['path']}" for f in FEATURES for t in f.get("tests") or []
               if t["tier"] == "T1" and t["path"].endswith(".py") and not t.get("needs_site") and not T1_MARKERS.search(read(t["path"]))]
        self.assertEqual(bad, [], "tier T1 needs a bench DB; relabel as T0")

    def test_tests_are_not_live_llm_modules(self):
        # T3 (live/LLM) is excluded from regression: it must not be listed as a deterministic test.
        live = re.compile(r"os\.environ\[.?(?:GEMINI|OPENAI|ANTHROPIC)_API_KEY|litellm\.(?:a)?completion\(")
        bad = [f"{f['id']}: {t['path']}" for f in FEATURES for t in f.get("tests") or []
               if t["path"].endswith(".py") and live.search(read(t["path"]))]
        self.assertEqual(bad, [])

    def test_report_tier_coverage_matrix(self):
        # Visible gap list: features that have no T0 test (only DB tests or nothing).
        no_t0 = [f["id"] for f in FEATURES if not any(t["tier"] == "T0" for t in f.get("tests") or [])]
        print(f"\n[coverage] features without a T0 test: {no_t0}", file=sys.stderr)
        self.assertLess(len(no_t0), len(FEATURES))


class ModuleLists(unittest.TestCase):
    def test_pytest_style_entries_exist_unique_and_nodes_resolve(self):
        entries = lines("scripts/qa/pytest_style_modules.txt")
        self.assertEqual(len(entries), len(set(entries)))
        whole = {e for e in entries if "::" not in e}
        files = [e for e in entries if "::" not in e]
        self.assertEqual(files, sorted(files), "file entries must stay sorted")
        for e in entries:
            path, _, node = e.partition("::")
            self.assertIn(path, TRACKED, e)
            if node:
                self.assertNotIn(path, whole, f"{path} listed whole and by node id (runs twice)")
                self.assertRegex(read(path), r"(?m)^(?:class|def|async def)\s+%s\b" % re.escape(node), e)

    def test_health_modules_are_dotted_unique_sorted_and_exist(self):
        mods = lines("scripts/qa/health_modules.txt")
        self.assertEqual(len(mods), len(set(mods)))
        self.assertEqual(mods, sorted(mods))
        for m in mods:
            self.assertIn(m.replace(".", "/") + ".py", TRACKED, m)

    def test_runner_scripts_reference_only_listed_files(self):
        for sh, lst in (("run_pytest_style.sh", "pytest_style_modules.txt"), ("rts_health_rerun.sh", "health_modules.txt")):
            text = read("scripts/qa/" + sh)
            self.assertIn(lst, text)
            for ref in re.findall(r"\b(?:\w+_modules\.txt)\b", text):
                self.assertEqual(ref, lst, f"{sh} references unexpected list {ref}")
            self.assertIn("scripts/qa/" + lst, TRACKED)
        self.assertIn("scripts/pytest_frappe_site.py", TRACKED)
        self.assertIn("scripts/ci_local/lane.sh", TRACKED)

    def test_runner_scripts_are_executable_shell(self):
        for sh in ("run_pytest_style.sh", "rts_health_rerun.sh"):
            self.assertTrue(read("scripts/qa/" + sh).startswith("#!/bin/bash"))
            r = subprocess.run(["bash", "-n", os.path.join(QA, sh)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
