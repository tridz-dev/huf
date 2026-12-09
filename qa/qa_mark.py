#!/usr/bin/env python3
"""Record a proven e2e run in qa/feature_registry.yaml (needs PyYAML; JSON registries work too).

Refuses when the evidence path is missing or empty, or the commit is not an ancestor of HEAD.
Note: rewriting YAML drops comments and anchors; review the diff.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_dirty import REPO, base_ok, load_registry  # noqa: E402


def evidence_ok(path):
    if os.path.isfile(path):
        return os.path.getsize(path) > 0
    if os.path.isdir(path):
        return any(os.path.getsize(os.path.join(d, f)) > 0 for d, _, fs in os.walk(path) for f in fs)
    return False


def mark(reg, ids, commit, run, evidence, providers, date, repo, head="HEAD", root=None):
    if not evidence_ok(evidence):
        raise SystemExit(f"refused: evidence path missing or empty: {evidence}")
    full = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", commit + "^{commit}"],
                          capture_output=True, text=True)
    if full.returncode or not base_ok(repo, commit, head):
        raise SystemExit(f"refused: {commit} is not a commit reachable from {head}")
    feats = {f["id"]: f for f in reg["features"]}
    missing = [i for i in ids if i not in feats]
    if missing:
        raise SystemExit(f"unknown feature ids: {', '.join(missing)}")
    for i in ids:
        feats[i]["last_e2e"] = {"commit": commit, "date": date, "run": run, "evidence": evidence,
                                "providers": providers}
    return reg


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("features", nargs="+")
    ap.add_argument("--commit", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--providers", default="")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--registry", default=os.path.join(REPO, "qa", "feature_registry.yaml"))
    ap.add_argument("--repo", default=REPO)
    a = ap.parse_args(argv)
    reg = load_registry(a.registry)
    providers = [p for p in a.providers.split(",") if p]
    mark(reg, a.features, a.commit, a.run, a.evidence, providers, a.date, a.repo)
    if a.registry.endswith(".json"):
        text = json.dumps(reg, indent=2) + "\n"
    else:
        import yaml
        text = yaml.safe_dump(reg, sort_keys=False, width=100)
    with open(a.registry, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"marked {', '.join(a.features)} at {a.commit}")


if __name__ == "__main__":
    main()
