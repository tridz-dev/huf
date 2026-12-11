#!/usr/bin/env python3
"""
Fail when a Python file in the huf package uses a name that is never defined or imported.

Bug class: a function uses `frappe.x()` or `json.loads()` without importing it. The
NameError only fires at call time, and a broad `except Exception` around the call turns it
into a silent no-op, so tests and review miss it. Ruff rule F821 (undefined-name) finds
these statically. This guard runs `ruff check --select F821` over `huf/` so a new one
fails the Standards check on the pull request.

Ruff must be installed (`pip install ruff`); a missing ruff is a failure, never a pass.
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_ruff(root, target):
    ruff = shutil.which("ruff")
    if ruff is None:
        print("ruff is not installed; run `python3 -m pip install ruff` (CI installs it)")
        return 2
    cmd = [ruff, "check", "--select", "F821", "--no-cache", "--output-format", "concise", target]
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
    out = (proc.stdout + proc.stderr).strip()
    if proc.returncode != 0:
        print(out)
        print("\nundefined names found (F821): import or define them. A broad except hides this at runtime.")
        return 1
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--target", default="huf")
    args = ap.parse_args(argv)
    return run_ruff(args.root, args.target)


if __name__ == "__main__":
    sys.exit(main())
