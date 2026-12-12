"""Local audit (not CI, not the runner default): stamped evidence still exists and still names the stamped SHA.

The QA report folder lives outside git, so this runs only when HUF_QA_AUDIT=1 and the folder exists
(override the folder with HUF_QA_ROOT). It detects rotted evidence and rewritten history (the
2026-12-03 history rewrite is the precedent). Run:
    HUF_QA_AUDIT=1 python3 -m unittest scripts.qa.freshness.test_evidence_pointers
The frozen-date staleness tests at the bottom are pure and always run.
"""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qa_dirty  # noqa: E402
import qa_mark  # noqa: E402

REG = qa_dirty.load_registry(os.path.join(qa_dirty.REPO, "scripts", "qa", "freshness", "feature_registry.yaml"))
QA_ROOT = os.environ.get("HUF_QA_ROOT", qa_mark.DEFAULT_QA_ROOT)
AUDIT = os.environ.get("HUF_QA_AUDIT") == "1" and os.path.isdir(QA_ROOT)


@unittest.skipUnless(AUDIT, "local audit: set HUF_QA_AUDIT=1 and have the QA report folder present")
class EvidenceAudit(unittest.TestCase):
    def stamped(self):
        return [(f["id"], f["last_e2e"]) for f in REG["features"]
                if f.get("last_e2e") and f["last_e2e"].get("evidence")]

    def test_there_is_evidence_to_audit(self):
        self.assertTrue(self.stamped())

    def test_evidence_exists_is_non_empty_and_names_the_short_sha(self):
        bad = []
        for fid, e in self.stamped():
            files = qa_mark.evidence_files(os.path.join(QA_ROOT, e["evidence"]))
            if not files:
                bad.append(f"{fid}: evidence missing or empty: {e['evidence']}")
            elif not qa_mark.mentions(files, str(e["commit"])[:7]):
                bad.append(f"{fid}: {e['evidence']} does not mention {str(e['commit'])[:7]}")
        self.assertEqual(bad, [])

    def test_stamped_commit_is_an_ancestor_of_head(self):
        bad = [f"{fid}: {e['commit']}" for fid, e in self.stamped()
               if not qa_dirty.base_ok(qa_dirty.REPO, str(e["commit"]), "HEAD")]
        self.assertEqual(bad, [], "unreachable stamped commits (rewritten history or wrong branch)")


class StalenessFrozenClock(unittest.TestCase):
    def test_age_days_with_frozen_today(self):
        today = datetime.date(2026, 12, 12)
        self.assertEqual(qa_dirty.age_days("2026-12-11", today), 1)
        self.assertEqual(qa_dirty.age_days(datetime.date(2026, 9, 13), today), 90)

    def test_default_age_limit_is_90_days(self):
        self.assertEqual(int(REG.get("default_max_age_days", 90)), 90)

    def test_l_cost_features_go_stale_after_the_limit_on_a_frozen_clock(self):
        limit = int(REG["default_max_age_days"])
        for f in REG["features"]:
            if f.get("cost") != "L" or not f.get("last_e2e"):
                continue
            d = f["last_e2e"]["date"]
            d = d if isinstance(d, datetime.date) else datetime.date.fromisoformat(str(d))
            self.assertLessEqual(qa_dirty.age_days(d, d + datetime.timedelta(days=limit)), limit)
            self.assertGreater(qa_dirty.age_days(d, d + datetime.timedelta(days=limit + 1)), limit)


if __name__ == "__main__":
    unittest.main()
