#!/usr/bin/env python3
"""Fast deterministic regression runner for Huf's agent features.

    python3 scripts/qa/run_fast.py                      # T0: pure unit, no DB, no network, no LLM (seconds)
    python3 scripts/qa/run_fast.py --t1 --bench B --site S   # + T1: bench DB tests via `bench run-tests`
    python3 scripts/qa/run_fast.py --t2                 # + T2: emulator tests (modules skip without HUF_TEST_* env)
    python3 scripts/qa/run_fast.py --feature knowledge.remote_backends --json out.json
    python3 scripts/qa/run_fast.py --t1 --bench B --site S --changed origin/develop   # T1/T2 only for touched features

Source of truth: the `tests:` list ({path, tier}) of each feature and unowned row in
scripts/qa/freshness/feature_registry.yaml. T3 (live/LLM/third-party) is never run; see docs/testing/LIVE_ONLY_T3.md.

T0 Python runs in one pytest process under a throwaway bench layout (temp sites dir, `frappe.init` bound, no database
connection), with a guard that refuses any non-loopback socket connection and with LLM API keys removed from the
environment. Frontend T0 files run through vitest when frontend/node_modules exists (else reported as skipped).
Randomness is seeded from HUF_TEST_SEED (default 1337). Exit code is non-zero on any failure or collection error.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "freshness"))
SEED = os.environ.get("HUF_TEST_SEED", "1337")
LLM_KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MISTRAL_API_KEY")


# ---------------------------------------------------------------- registry
def load_entries():
    import qa_dirty
    reg = qa_dirty.load_registry(os.path.join(HERE, "freshness", "feature_registry.yaml"))
    rows = list(reg["features"]) + list(reg.get("unowned") or [])
    return qa_dirty, [(r["id"], t["path"], t["tier"], r.get("depends_on") or []) for r in rows for t in r.get("tests") or []]


def select(entries, tier, feature, changed, qa_dirty):
    out = [e for e in entries if e[2] == tier and (not feature or e[0] == feature or e[0].startswith(feature + "."))]
    if changed and tier != "T0":
        files = subprocess.run(["git", "-C", REPO, "diff", "--name-only", f"{changed}...HEAD"], capture_output=True,
                               text=True, check=True).stdout.split()
        out = [e for e in out if any(qa_dirty.Globs(e[3]).match(f) for f in files)
               or any(f == e[1] for f in files)]
    seen, uniq = set(), []
    for e in out:
        if e[1] not in seen:
            seen.add(e[1])
            uniq.append(e)
    return uniq


# ---------------------------------------------------------------- child: pytest inside a bound frappe, socket guarded
def child(args):
    import random
    import socket
    random.seed(int(SEED))
    for k in LLM_KEYS:
        os.environ.pop(k, None)
    if not args.allow_network:
        real = socket.socket.connect

        def guarded(self, address, *a, **k):
            host = address[0] if isinstance(address, tuple) else address
            if isinstance(address, tuple) and str(host) not in ("127.0.0.1", "::1", "localhost"):
                raise OSError(f"HUF regression guard: outbound connection to {host!r} blocked")
            return real(self, address, *a, **k)
        socket.socket.connect = guarded
    import frappe
    frappe.init(site="t0.localhost", sites_path=os.getcwd())
    frappe.get_installed_apps = lambda *a, **k: ["frappe", "huf"]   # no DB in T0: installed_apps normally comes from it

    class NoDB:
        """T0 database stand-in: any call that is not patched by the test fails loudly."""
        def __getattr__(self, name):
            def refuse(*a, **k):
                raise RuntimeError(f"T0 test touched the database: frappe.db.{name}() (mock it or move the test to T1)")
            return refuse

    frappe.local.db = NoDB()
    frappe.local.session = frappe._dict(user="Guest", data=frappe._dict(), sid="Guest")
    frappe.local.flags.in_test = True
    import pytest

    res = {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 0, "errors": 0, "skips": {}, "failures": []}

    class Collect:
        def pytest_runtest_logreport(self, report):
            if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
                if hasattr(report, "wasxfail"):
                    res["xfailed" if report.skipped else "failed"] += 1
                    if not report.skipped:
                        res["failures"].append(report.nodeid + " (unexpected xpass)")
                elif report.passed:
                    res["passed"] += 1
                elif report.skipped:
                    res["skipped"] += 1
                    reason = str(report.longrepr[2]) if isinstance(report.longrepr, tuple) else "skipped"
                    res["skips"].setdefault(reason[:120], []).append(report.nodeid)
                else:
                    res["errors" if report.when == "setup" else "failed"] += 1
                    last = str(report.longreprtext).strip().splitlines()[-1][:160] if getattr(report, "longreprtext", "") else ""
                    res["failures"].append(f"{report.nodeid} :: {last}")

        def pytest_collectreport(self, report):
            if report.failed:
                res["errors"] += 1
                res["failures"].append(f"collect:{report.nodeid}")

    argv = ["-q", "-p", "no:cacheprovider", "--rootdir", REPO, "-c", os.path.join(REPO, "pyproject.toml"),
            "-o", "addopts=-p scripts.pytest_frappe_stub", "--tb=short"] + [os.path.join(REPO, f) for f in args.files]
    rc = pytest.main(argv, plugins=[Collect()])
    res["rc"] = int(rc)
    res["skip_summary"] = {k: len(v) for k, v in res.pop("skips").items()}
    with open(args.out, "w") as fh:
        json.dump(res, fh)
    return 0


# ---------------------------------------------------------------- parent helpers
def find_python():
    cands = [os.environ.get("HUF_QA_PYTHON")] + [os.path.expanduser(f"~/frappe/benches/{b}/env/bin/python")
                                                  for b in ("hf-huf2", "huf", "huf-dai-core")] + [sys.executable]
    for py in filter(None, cands):
        if os.path.exists(py) and subprocess.run([py, "-c", "import frappe, pytest"], capture_output=True).returncode == 0:
            return py
    return None


def run_python_group(py, files, allow_network, env_extra=None):
    tmp = tempfile.mkdtemp(prefix="huf-t0-")
    try:
        sites = os.path.join(tmp, "sites")
        os.makedirs(os.path.join(sites, "t0.localhost", "logs"))
        os.makedirs(os.path.join(tmp, "logs"))
        with open(os.path.join(sites, "t0.localhost", "site_config.json"), "w") as fh:
            json.dump({"db_name": "t0", "db_type": "mariadb", "db_password": "x"}, fh)
        with open(os.path.join(sites, "apps.txt"), "w") as fh:
            fh.write("frappe\nhuf\n")
        with open(os.path.join(sites, "common_site_config.json"), "w") as fh:
            fh.write("{}")
        out = os.path.join(tmp, "res.json")
        env = dict(os.environ, PYTHONPATH=REPO, HUF_TEST_SEED=SEED, **(env_extra or {}))
        cmd = [py, os.path.abspath(__file__), "--child", "--out", out, "--files", *files] + (["--allow-network"] if allow_network else [])
        p = subprocess.run(cmd, cwd=sites, env=env, capture_output=True, text=True)
        if not os.path.exists(out):
            return {"passed": 0, "failed": 0, "errors": 1, "skipped": 0, "xfailed": 0, "failures": ["child crashed: " + p.stderr[-600:]],
                    "skip_summary": {}}
        with open(out) as fh:
            return json.load(fh)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_vitest(files):
    fe = os.path.join(REPO, "frontend")
    if not os.path.isdir(os.path.join(fe, "node_modules")):
        return {"passed": 0, "failed": 0, "errors": 0, "skipped": len(files), "xfailed": 0, "failures": [],
                "skip_summary": {"frontend/node_modules missing (run `npm ci` in frontend/, jsdom is required)": len(files)}}
    out = os.path.join(tempfile.mkdtemp(prefix="huf-vt-"), "v.json")
    rel = [f[len("frontend/"):] for f in files]
    subprocess.run(["npx", "--no-install", "vitest", "run", "--reporter=json", f"--outputFile={out}", *rel], cwd=fe,
                   capture_output=True, text=True)
    if not os.path.exists(out):
        return {"passed": 0, "failed": 0, "errors": 1, "skipped": 0, "xfailed": 0, "failures": ["vitest produced no report"], "skip_summary": {}}
    with open(out) as fh:
        j = json.load(fh)
    failed = [f"{t['name']}: {a['fullName']}" for t in j.get("testResults", []) for a in t.get("assertionResults", []) if a["status"] == "failed"]
    errs = [t["name"] for t in j.get("testResults", []) if t["status"] == "failed" and not t.get("assertionResults")]
    return {"passed": j.get("numPassedTests", 0), "failed": len(failed), "errors": len(errs), "skipped": j.get("numPendingTests", 0) + j.get("numTodoTests", 0),
            "xfailed": 0, "failures": failed + [f"suite failed to start: {e}" for e in errs], "skip_summary": {}}


def run_bench_t1(bench, site, files):
    res = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "xfailed": 0, "failures": [], "skip_summary": {}, "reruns": []}
    for f in files:
        mod = f[:-3].replace("/", ".")
        for attempt in (1, 2):
            p = subprocess.run(["bench", "--site", site, "run-tests", "--app", "huf", "--module", mod], cwd=bench,
                               capture_output=True, text=True, env=dict(os.environ, HUF_TEST_SEED=SEED))
            tail = (p.stdout + p.stderr)
            if p.returncode == 0:
                res["passed"] += 1
                break
            if attempt == 1 and ("1020" in tail or "Deadlock" in tail):
                res["reruns"].append(mod)   # known tabSeries deadlock: one rerun, reported
                continue
            res["failed"] += 1
            res["failures"].append(f"{mod}: {tail[-300:]}")
            break
    res["unit"] = "modules"
    return res


def run_tier(tier, entries, args, py):
    py_files = [e[1] for e in entries if e[1].endswith(".py")]
    fe_files = [e[1] for e in entries if e[1].endswith((".ts", ".tsx"))]
    total = {"tier": tier, "files": len(entries), "passed": 0, "failed": 0, "errors": 0, "skipped": 0, "xfailed": 0,
             "failures": [], "skip_summary": {}, "seconds": 0.0}
    t0 = time.time()
    parts = []
    if tier == "T1":
        if not (args.bench and args.site):
            parts.append({"skipped": len(entries), "skip_summary": {"T1 needs --bench DIR --site SITE (repo linked into that bench)": len(entries)}})
        else:
            parts.append(run_bench_t1(args.bench, args.site, py_files))
    else:
        if py_files:
            parts.append(run_python_group(py, py_files, allow_network=(tier == "T2")) if py else
                         {"errors": 1, "failures": ["no python with frappe+pytest (set HUF_QA_PYTHON)"]})
        if fe_files and tier == "T0":
            parts.append(run_vitest(fe_files))
    for p in parts:
        for k in ("passed", "failed", "errors", "skipped", "xfailed"):
            total[k] += p.get(k, 0)
        total["failures"] += p.get("failures", [])
        for k, v in p.get("skip_summary", {}).items():
            total["skip_summary"][k] = total["skip_summary"].get(k, 0) + v
        if p.get("reruns"):
            total.setdefault("reruns", []).extend(p["reruns"])
    total["seconds"] = round(time.time() - t0, 1)
    return total


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--t0", action="store_true", help="T0 (the default when no tier flag is given)")
    ap.add_argument("--t1", action="store_true")
    ap.add_argument("--t2", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--feature")
    ap.add_argument("--changed", metavar="BASE", help="T1/T2: only features whose depends_on globs match files changed since BASE")
    ap.add_argument("--bench")
    ap.add_argument("--site")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--out", help=argparse.SUPPRESS)
    ap.add_argument("--files", nargs="*", help=argparse.SUPPRESS)
    ap.add_argument("--allow-network", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.child:
        sys.exit(child(args))
    tiers = ["T0", "T1", "T2"] if args.all else [t for t, on in (("T0", args.t0), ("T1", args.t1), ("T2", args.t2)) if on] or ["T0"]
    if (args.t1 or args.t2) and not args.t0 and not args.all:
        tiers = [t for t in tiers if t != "T0"] or tiers
    qa_dirty, entries = load_entries()
    plan = {t: select(entries, t, args.feature, args.changed, qa_dirty) for t in tiers}
    if args.list:
        for t, es in plan.items():
            for e in es:
                print(t, e[0], e[1])
        return 0
    py = find_python()
    print(f"seed={SEED} python={py} tiers={tiers}")
    results = []
    for t in tiers:
        r = run_tier(t, plan[t], args, py)
        results.append(r)
        print(f"{t}: {r['files']} files, passed={r['passed']} failed={r['failed']} errors={r['errors']} "
              f"skipped={r['skipped']} xfailed={r['xfailed']} in {r['seconds']}s")
        for reason, n in sorted(r["skip_summary"].items()):
            print(f"   skipped {n}: {reason}")
        for f in r["failures"]:
            print("   FAIL", f)
        for m in r.get("reruns", []):
            print("   RERAN (1020 deadlock)", m)
    summary = {"seed": SEED, "tiers": results, "ok": all(r["failed"] == 0 and r["errors"] == 0 for r in results)}
    if args.json_out:
        with open(args.json_out, "w") as fh:
            json.dump(summary, fh, indent=1)
    print("RESULT", "PASS" if summary["ok"] else "FAIL")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
