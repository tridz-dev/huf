#!/usr/bin/env python3
"""Record a proven e2e run in scripts/qa/freshness/feature_registry.yaml (or a .json registry).

Refuses when the evidence path (resolved under --qa-root) is missing or empty, when the
commit is not an ancestor of HEAD, or when no evidence file mentions the commit's short SHA.
YAML is edited in place (only the feature's last_e2e block), so comments and anchors survive.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_dirty import REPO, base_ok, load_registry  # noqa: E402

LEVELS = ["live", "live-api", "real-db", "unit"]
DEFAULT_QA_ROOT = "/home/ubuntu/Code/Huf/agent-settings-qa"


def evidence_files(path):
    if os.path.isfile(path):
        return [path] if os.path.getsize(path) > 0 else []
    out = []
    if os.path.isdir(path):
        for d, _, fs in os.walk(path):
            out += [os.path.join(d, f) for f in fs if os.path.getsize(os.path.join(d, f)) > 0]
    return out


def mentions(files, sha, limit=8_000_000):
    for f in files:
        try:
            with open(f, "rb") as fh:
                if sha.encode() in fh.read(limit):
                    return True
        except OSError:
            continue
    return False


def resolve_commit(repo, commit, head):
    p = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", commit + "^{commit}"],
                       capture_output=True, text=True)
    if p.returncode or not base_ok(repo, commit, head):
        raise SystemExit(f"refused: {commit} is not a commit reachable from {head}")
    return p.stdout.strip()


def check(commit, evidence, qa_root, repo, head="HEAD"):
    """-> (full_sha, evidence_ref). Raises SystemExit on refusal."""
    path = evidence if os.path.isabs(evidence) else os.path.join(qa_root, evidence)
    files = evidence_files(path)
    if not files:
        raise SystemExit(f"refused: evidence path missing or empty: {path}")
    full = resolve_commit(repo, commit, head)
    if not mentions(files, full[:7]):
        raise SystemExit(f"refused: no evidence file under {path} mentions commit {full[:7]}")
    return full


def yaml_block(feature_id, text):
    """(start, end) line indexes of the feature's last_e2e entry, plus the lines."""
    lines = text.split("\n")
    try:
        i = lines.index(f"  - id: {feature_id}")
    except ValueError:
        raise SystemExit(f"feature {feature_id!r} not found as a block entry in the registry")
    j = i + 1
    while j < len(lines) and not re.match(r"  - ", lines[j]) and not re.match(r"\S", lines[j]):
        j += 1
    for k in range(i + 1, j):
        if lines[k].startswith("    last_e2e:"):
            e = k + 1
            while e < j and (lines[e].startswith("     ") or not lines[e].strip()):
                e += 1
            while e > k + 1 and not lines[e - 1].strip():
                e -= 1
            return lines, k, e
    return lines, j, j  # no last_e2e yet: insert at end of the block


def new_lines(rec):
    out = ["    last_e2e:"]
    for k, v in rec.items():
        if k == "providers":
            out.append(f"      providers: [{', '.join(v)}]")
        else:
            out.append(f"      {k}: {json.dumps(v) if isinstance(v, str) else v}")
    return out


def mark_yaml(text, feature_id, rec):
    lines, s, e = yaml_block(feature_id, text)
    old = "\n".join(lines[s:e])
    m = re.search(r"&([\w-]+)", old)
    if m and re.search(r"\*%s\b" % re.escape(m.group(1)), text):
        raise SystemExit(f"refused: {feature_id}'s last_e2e anchors &{m.group(1)}, aliased by other "
                         "features. Give those their own block first (marking would change them too).")
    lines[s:e] = new_lines(rec)
    return "\n".join(lines)


def dropped(old, rec):
    """Human-readable list of what re-marking discards from the old last_e2e."""
    if not old:
        return []
    out = [f"{k}: {old[k]!r}" for k in old if k not in rec and old[k] not in (None, "", [])]
    if old.get("attested_by"):
        out.append(f"attested ({old['attested_by']}) -> evidence-backed")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("features", nargs="+")
    ap.add_argument("--commit", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--providers", default="")
    ap.add_argument("--level", required=True, choices=LEVELS,
                    help="what the evidence proves: live e2e, live API only, real-DB tests, or unit tests")
    ap.add_argument("--partial", action="store_true", help="stamp as partial: the evidence covers only part of the feature")
    ap.add_argument("--notes", default="", help="scope note stored with the stamp (use with --partial)")
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    ap.add_argument("--qa-root", default=DEFAULT_QA_ROOT)
    ap.add_argument("--registry", default=os.path.join(REPO, "scripts", "qa", "freshness", "feature_registry.yaml"))
    ap.add_argument("--repo", default=REPO)
    a = ap.parse_args(argv)
    reg = load_registry(a.registry)
    ids = {f["id"] for f in reg["features"]}
    missing = [i for i in a.features if i not in ids]
    if missing:
        raise SystemExit(f"unknown feature ids: {', '.join(missing)}")
    old = {f["id"]: f.get("last_e2e") for f in reg["features"]}
    full = check(a.commit, a.evidence, a.qa_root, a.repo)
    rec = {"commit": full, "date": a.date, "run": a.run, "evidence": a.evidence,
           "providers": [p for p in a.providers.split(",") if p], "level": a.level}
    if a.partial:
        rec["partial"] = True
    if a.notes:
        rec["notes"] = a.notes
    if a.registry.endswith(".json"):
        for f in reg["features"]:
            if f["id"] in a.features:
                f["last_e2e"] = dict(rec)
        text = json.dumps(reg, indent=2) + "\n"
    else:
        text = open(a.registry, encoding="utf-8").read()
        for fid in a.features:
            text = mark_yaml(text, fid, rec)
    with open(a.registry, "w", encoding="utf-8") as fh:
        fh.write(text)
    for fid in a.features:
        lost = dropped(old.get(fid), rec)
        if lost:
            print(f"{fid}: replaced old last_e2e ({(old[fid] or {}).get('commit')}); dropped: " + "; ".join(lost))
    print(f"marked {', '.join(a.features)} at {full}")


if __name__ == "__main__":
    main()
