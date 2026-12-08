"""Run every Decision Runtime and REST v1 test module with the runner each one needs.

unittest / FrappeTestCase modules run through ``bench run-tests``; modules written as plain
pytest functions or classes run through pytest (``bench run-tests`` would import them and
report success without running a case). One command covers both:

    python huf/ai/decision/tests/run_suite.py --bench ~/frappe/benches/<bench> --site <site>

pytest uses the bench virtualenv's python; ``bench`` must be on PATH. A module that mixes both styles runs under both. ``--list`` prints the split without
running anything. The exit status is non-zero if either runner fails.
"""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[4]
TEST_DIRS = (APP_ROOT / "huf/ai/decision/tests", APP_ROOT / "huf/api/v1/tests")
EXCLUDED = {"conftest.py", "_helpers.py", "_transport_helpers.py", "backend_conformance.py"}


def styles(path: Path) -> tuple[bool, bool]:
	"""Return (needs bench run-tests, needs pytest) for one module."""
	tree = ast.parse(path.read_text(encoding="utf-8"))
	unit = pytest_style = False
	for node in tree.body:
		if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
			pytest_style = True
		elif isinstance(node, ast.ClassDef) and node.name.startswith("Test") and not node.bases:
			pytest_style = True
		elif isinstance(node, ast.ClassDef) and any("TestCase" in ast.unparse(base) for base in node.bases):
			unit = True
	return unit, pytest_style


def discover() -> tuple[list[Path], list[Path]]:
	"""Split test modules into (bench run-tests, pytest); a mixed module appears in both."""
	unit, pytest_style = [], []
	for directory in TEST_DIRS:
		for path in sorted(directory.glob("test_*.py")):
			if path.name in EXCLUDED:
				continue
			needs_unit, needs_pytest = styles(path)
			if needs_unit or not needs_pytest:
				unit.append(path)
			if needs_pytest:
				pytest_style.append(path)
	return unit, pytest_style


def module_name(path: Path) -> str:
	return ".".join(path.relative_to(APP_ROOT).with_suffix("").parts)


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--bench", type=Path, help="bench directory (its env/bin/python is used)")
	parser.add_argument("--site", help="site name, also exported as HUF_TEST_SITE for pytest")
	parser.add_argument("--keep-debris", action="store_true",
		help="skip the final removal of fixture rows the run committed (Frappe test records, tagged rows)")
	parser.add_argument("--list", action="store_true", help="print the runner split and exit")
	args = parser.parse_args()

	unit, pytest_style = discover()
	if args.list:
		print("bench run-tests:", *map(module_name, unit), sep="\n  ")
		print("pytest:", *(str(p.relative_to(APP_ROOT)) for p in pytest_style), sep="\n  ")
		return 0
	if not args.bench or not args.site:
		parser.error("--bench and --site are required unless --list is given")

	python = str(args.bench / "env/bin/python")
	status = 0
	env = {**os.environ, "HUF_TEST_SITE": args.site}
	for path in unit:
		cmd = ["bench", "--site", args.site, "run-tests", "--app", "huf",
			"--module", module_name(path)]
		status |= subprocess.run(cmd, cwd=args.bench, env=env).returncode
	if pytest_style:
		cmd = [python, "-m", "pytest", "-q", "-rs", *(str(p) for p in pytest_style)]
		status |= subprocess.run(cmd, cwd=APP_ROOT, env=env).returncode
	if not args.keep_debris:
		# Frappe recreates its `_Test*` records on every run and some suites commit; sweep them.
		cmd = ["bench", "--site", args.site, "execute",
			"huf.ai.decision.tests.cleanup_leaked_rows.run", "--kwargs", "{'apply': 1}"]
		subprocess.run(cmd, cwd=args.bench, env=env)
	return 1 if status else 0


if __name__ == "__main__":
	sys.exit(main())
