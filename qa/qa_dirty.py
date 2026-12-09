#!/usr/bin/env python3
"""Report which features need an e2e re-run, from git diff against each last_e2e commit.

Classes (worst first): never-tested, full-rerun, dirty, smoke, clean.
Exit: 0 all clean, 1 work needed, 2 uncovered changed files or bad input.
"""
import argparse
import json
import os
import re
import subprocess
import sys

ORDER = ["clean", "smoke", "dirty", "full-rerun", "never-tested"]
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_registry(path):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if path.endswith(".json"):
        return json.loads(text)
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML missing: install it or convert the registry to JSON (.json)")
    return yaml.safe_load(text)


def glob_re(pat):
    out, i = "", 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile("^" + out + "$")


class Globs:
    def __init__(self, pats):
        self.res = [glob_re(p) for p in (pats or [])]

    def match(self, path):
        return any(r.match(path) for r in self.res)


def git(args, repo):
    p = subprocess.run(["git", "-C", repo] + args, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stderr.strip())
    return p.stdout


def base_ok(repo, base, head):
    try:
        git(["merge-base", "--is-ancestor", base, head], repo)
        return True
    except RuntimeError:
        return False


def diff_entries(repo, base, head):
    """Return list of (status, [paths]); status is A, M, D, T, R100, R85 ..."""
    raw = git(["diff", "--name-status", "-z", "-M90", f"{base}..{head}"], repo)
    parts = raw.split("\0")
    out, i = [], 0
    while i < len(parts) and parts[i]:
        st = parts[i]
        n = 2 if st[0] in "RC" else 1
        out.append((st, parts[i + 1 : i + 1 + n]))
        i += 1 + n
    return out


def classify_entries(entries):
    """Flatten to {path: kind} where kind is 'change' or 'rename' (pure, R100)."""
    res = {}
    for st, paths in entries:
        kind = "rename" if st == "R100" else "change"
        for p in paths:  # renames and copies touch both old and new path; deletes count
            if res.get(p) != "change":
                res[p] = kind
    return res


def resolve(reg):
    feats = {f["id"]: dict(f) for f in reg["features"]}
    for f in feats.values():
        uses = list(f.get("uses") or [])
        par = feats.get(f.get("parent"))
        while par:  # children inherit uses only; their own depends_on stays their own
            uses += [u for u in (par.get("uses") or []) if u not in uses]
            par = feats.get(par.get("parent"))
        f["uses"] = uses
    return feats


def edge_closure(shared, names):
    seen, stack = set(), list(names)
    while stack:
        n = stack.pop()
        if n in seen or n not in shared:
            continue
        seen.add(n)
        stack += shared[n].get("uses") or []
    return seen


def analyze(reg, repo, head="HEAD"):
    ignore = Globs(reg.get("ignore"))
    glob_dirty = Globs(reg.get("global_dirty"))
    shared = reg.get("shared") or {}
    feats = resolve(reg)
    cache, all_changed = {}, {}
    results = {}
    own = {i: Globs(f.get("depends_on")) for i, f in feats.items()}
    edge = {n: Globs(s.get("paths")) for n, s in shared.items()}

    for fid, f in feats.items():
        le = f.get("last_e2e")
        base = le.get("commit") if le else None
        r = {"id": fid, "base": base, "class": "clean", "files": [], "smoke_files": [],
             "recipe": f.get("recipe"), "smoke": f.get("smoke"), "cost": f.get("cost"),
             "attested": bool(le and le.get("attested_by")), "note": None}
        results[fid] = r
        if not base:
            r["class"] = "never-tested"
            continue
        if not base_ok(repo, base, head):
            r["class"], r["note"] = "never-tested", "base-missing (not an ancestor of HEAD)"
            continue
        if base not in cache:
            cache[base] = classify_entries(diff_entries(repo, base, head))
            for p, k in cache[base].items():
                if all_changed.get(p) != "change":
                    all_changed[p] = k
        changed = {p: k for p, k in cache[base].items() if not ignore.match(p)}
        if any(glob_dirty.match(p) for p in changed):
            r["class"] = "full-rerun"
            r["files"] = sorted(p for p in changed if glob_dirty.match(p))
            continue
        dirty, smoke = [], []
        for p, k in changed.items():
            if own[fid].match(p):
                (smoke if k == "rename" else dirty).append(p)
        edges = edge_closure(shared, f["uses"])
        for p in changed:
            if any(edge[e].match(p) for e in edges) and p not in dirty:
                smoke.append(p)
        r["files"], r["smoke_files"] = sorted(dirty), sorted(set(smoke))
        r["class"] = "dirty" if dirty else ("smoke" if smoke else "clean")

    # tree propagation: dirty child -> parent dirty; dirty parent -> children >= smoke
    def rank(c):
        return ORDER.index(c)
    for _ in range(len(feats)):
        moved = False
        for fid, f in feats.items():
            par = f.get("parent")
            if not par or par not in results:
                continue
            c, p = results[fid], results[par]
            if p["base"] and c["class"] == "dirty" and rank(p["class"]) < rank("dirty"):
                p["class"], moved = "dirty", True
                p["note"] = f"child {fid} dirty"
            if c["base"] and rank(p["class"]) >= rank("dirty") and rank(c["class"]) < rank("smoke"):
                c["class"], moved = "smoke", True
                c["note"] = f"parent {par} {p['class']}"
        if not moved:
            break

    covered = Globs([g for f in feats.values() for g in (f.get("depends_on") or [])]
                    + [g for s in shared.values() for g in (s.get("paths") or [])]
                    + list(reg.get("global_dirty") or []))
    uncovered = sorted(p for p in all_changed if not ignore.match(p) and not covered.match(p))
    return results, uncovered


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--registry", default=os.path.join(REPO, "qa", "feature_registry.yaml"))
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--allow-uncovered", action="store_true", help="report but do not fail on uncovered files")
    a = ap.parse_args(argv)
    reg = load_registry(a.registry)
    results, uncovered = analyze(reg, a.repo, a.head)
    worst = max((r["class"] for r in results.values()), key=ORDER.index)
    if a.json:
        print(json.dumps({"head": a.head, "features": list(results.values()), "uncovered": uncovered}, indent=2))
    else:
        for r in results.values():
            tag = " (attested)" if r["attested"] and r["base"] else ""
            print(f"{r['id']:28} {r['class']:13} base={r['base'] or '-'}{tag}  cost={r['cost'] or '-'}")
            for p in r["files"][:5]:
                print(f"    dirty: {p}")
            if len(r["files"]) > 5:
                print(f"    ... {len(r['files']) - 5} more dirty files")
            for p in r["smoke_files"][:3]:
                print(f"    smoke: {p}")
            if len(r["smoke_files"]) > 3:
                print(f"    ... {len(r['smoke_files']) - 3} more smoke files")
            if r["note"]:
                print(f"    note: {r['note']}")
            if r["class"] in ("dirty", "never-tested", "full-rerun") and r["recipe"]:
                print(f"    recipe: {r['recipe']}")
            elif r["class"] == "smoke" and (r["smoke"] or r["recipe"]):
                print(f"    smoke recipe: {r['smoke'] or r['recipe']}")
        if uncovered:
            print(f"\nUNCOVERED changed files ({len(uncovered)}), registry must grow:")
            for p in uncovered:
                print(f"  {p}")
    if uncovered and not a.allow_uncovered:
        return 2
    return 0 if worst == "clean" else 1


if __name__ == "__main__":
    sys.exit(main())
