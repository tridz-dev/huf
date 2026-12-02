# ruff: noqa: TRY300
"""CI regression gate: compare a report to a stored baseline with tolerance (pure)."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

DEFAULT_TOLERANCE = 0.02
DEFAULT_GATED = ("recall@5", "mrr", "abstain_accuracy", "permission_accuracy")


@dataclass
class GateResult:
	passed: bool
	failures: list[str] = field(default_factory=list)
	deltas: dict[str, float] = field(default_factory=dict)


def compare_reports(
	report: dict,
	baseline: dict,
	tolerance: float | dict = DEFAULT_TOLERANCE,
	metrics: tuple | list | None = None,
) -> GateResult:
	"""Fail when a gated metric drops by more than its tolerance versus baseline.

	Metrics absent from the baseline are skipped; metrics present in the baseline but
	missing from the report fail (a silently dropped metric is a regression).
	"""
	base_m, cur_m = baseline.get("metrics", {}), report.get("metrics", {})
	k = baseline.get("k") or report.get("k")
	default = [f"recall@{k}" if m == "recall@5" and k else m for m in DEFAULT_GATED]
	names = list(metrics) if metrics else [m for m in default if m in base_m] or sorted(base_m)
	if baseline.get("k") and report.get("k") and baseline["k"] != report["k"]:
		return GateResult(False, [f"k mismatch: baseline {baseline['k']} vs report {report['k']}"])
	result = GateResult(True)
	for name in names:
		if name not in base_m:
			continue
		tol = tolerance.get(name, DEFAULT_TOLERANCE) if isinstance(tolerance, dict) else tolerance
		if name not in cur_m:
			result.failures.append(f"{name}: missing from report")
			continue
		delta = cur_m[name] - base_m[name]
		result.deltas[name] = round(delta, 6)
		if delta < -tol - 1e-12:
			result.failures.append(
				f"{name}: {cur_m[name]:.4f} vs baseline {base_m[name]:.4f} (drop {-delta:.4f} > {tol})"
			)
	result.passed = not result.failures
	return result


def check_files(report_path: str, baseline_path: str, tolerance: float = DEFAULT_TOLERANCE) -> dict:
	"""Usable via ``bench execute``; raises on regression so CI exits non-zero."""
	with open(report_path, encoding="utf-8") as fh:
		report = json.load(fh)
	with open(baseline_path, encoding="utf-8") as fh:
		baseline = json.load(fh)
	res = compare_reports(report, baseline, tolerance)
	if not res.passed:
		raise AssertionError("Retrieval regression gate failed: " + "; ".join(res.failures))
	return {"passed": True, "deltas": res.deltas}


def main(argv=None) -> int:
	args = list(sys.argv[1:] if argv is None else argv)
	if len(args) < 2:
		print("usage: python gate.py REPORT.json BASELINE.json [TOLERANCE]")
		return 2
	try:
		print(
			json.dumps(check_files(args[0], args[1], float(args[2]) if len(args) > 2 else DEFAULT_TOLERANCE))
		)
		return 0
	except AssertionError as e:
		print(str(e))
		return 1


if __name__ == "__main__":
	sys.exit(main())
