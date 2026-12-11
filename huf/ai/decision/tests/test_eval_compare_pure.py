"""Pure test of the run comparison (no site needed)."""

from __future__ import annotations

import unittest

from huf.ai.decision.evaluation.compare import compare_runs_data


def _run(name, version, accuracy, correct_by_case, fingerprint="fp", eval_set="EVS-1"):
	return {
		"name": name,
		"eval_set": eval_set,
		"set_fingerprint": fingerprint,
		"policy_version": version,
		"deployments": ["d1"],
		"status": "Done",
		"finished_at": None,
		"metrics": {
			"by_deployment": {
				"d1": {"accuracy": accuracy, "p95_latency_ms": 10 * version, "n_cases": len(correct_by_case)}
			}
		},
		"results": [
			{"case_idx": i, "deployment": "d1", "correct": ok} for i, ok in enumerate(correct_by_case)
		],
	}


class CompareTests(unittest.TestCase):
	def test_deltas_and_flips(self):
		a = _run("EVR-1", 1, 0.5, [True, False, True])
		b = _run("EVR-2", 2, 0.75, [True, True, False])
		out = compare_runs_data([a, b])
		self.assertTrue(out["fingerprint_match"])
		base, other = out["rows"]
		self.assertIsNone(base["deltas"])
		self.assertAlmostEqual(other["deltas"]["accuracy"], 0.25)
		self.assertEqual(other["deltas"]["p95_latency_ms"], 10)
		self.assertIsNone(other["deltas"]["macro_f1"])
		self.assertEqual([d["case_idx"] for d in out["case_diffs"]], [1, 2])
		self.assertEqual(out["case_diffs"][0]["by_run"], {"EVR-1": False, "EVR-2": True})

	def test_fingerprint_mismatch_hides_flips(self):
		a = _run("EVR-1", 1, 0.5, [True])
		b = _run("EVR-2", 1, 0.5, [False], fingerprint="other")
		out = compare_runs_data([a, b])
		self.assertTrue(out["same_set"])
		self.assertFalse(out["fingerprint_match"])
		self.assertEqual(out["case_diffs"], [])

	def test_different_sets(self):
		out = compare_runs_data(
			[_run("EVR-1", 1, 0.5, [True]), _run("EVR-2", 1, 0.5, [True], eval_set="EVS-2")]
		)
		self.assertFalse(out["same_set"])


if __name__ == "__main__":
	unittest.main()
