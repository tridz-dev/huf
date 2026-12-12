#!/usr/bin/env python3
"""Report which features need an e2e re-run, from git diff against each last_e2e commit.

Classes (worst first): never-tested, full-rerun, dirty, smoke, clean.
Exit: 0 when every owned feature is clean, 1 when owned features need work, 2 with --strict when unowned or uncovered files changed.
"""
import argparse
import json
import os
import re
import subprocess
import sys

ORDER = ["clean", "smoke", "dirty", "full-rerun", "never-tested"]
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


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
        uses, stack, anc = list(f.get("uses") or []), list(f.get("stack") or []), []
        par = feats.get(f.get("parent"))
        while par:  # children inherit uses and stack; the parent's depends_on gives them smoke only
            uses += [u for u in (par.get("uses") or []) if u not in uses]
            stack += [x for x in (par.get("stack") or []) if x not in stack]
            anc += list(par.get("depends_on") or [])
            par = feats.get(par.get("parent"))
        f["uses"], f["stack"], f["parent_depends_on"] = uses, stack, anc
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


HOOKS = "huf/hooks.py"
HOOKS_FILES = [HOOKS, "huf/hooks_permissions.py"]  # blocks move between these; moves cancel out
PATCHES = "huf/patches.txt"
PY_DEPS = "pyproject.toml"
FE_DEPS = ["frontend/package.json", "frontend/package-lock.json"]
MANIFESTS = HOOKS_FILES + [PATCHES, PY_DEPS] + FE_DEPS


def norm_name(n):
    return re.sub(r"[-_.]+", "-", n.strip().lower())


def norm_doctype(n):
    return re.sub(r"[\s-]+", "_", n.strip().lower())


def show(repo, rev, path):
    p = subprocess.run(["git", "-C", repo, "show", f"{rev}:{path}"], capture_output=True, text=True)
    return p.stdout if p.returncode == 0 else ""


def py_specs(text):
    """-> ({name: spec}, {frappe pin entries})"""
    if not text.strip():
        return {}, {}
    import tomllib
    d = tomllib.loads(text)
    reqs = list(d.get("project", {}).get("dependencies", []))
    for v in d.get("project", {}).get("optional-dependencies", {}).values():
        reqs += v
    specs = {}
    for r in reqs:
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", r)
        if m:
            specs[norm_name(m.group(1))] = specs.get(norm_name(m.group(1)), "") + r.strip()
    pin = d.get("tool", {}).get("bench", {}).get("frappe-dependencies", {})
    return specs, dict(pin)


def js_specs(pkg_text, lock_text):
    out = {}
    if pkg_text.strip():
        d = json.loads(pkg_text)
        for sec in ("dependencies", "devDependencies", "peerDependencies", "overrides", "resolutions"):
            for k, v in (d.get(sec) or {}).items():
                out[norm_name(k)] = out.get(norm_name(k), "") + json.dumps(v, sort_keys=True)
    if lock_text.strip():
        for k, v in (json.loads(lock_text).get("packages") or {}).items():
            if k:
                name = norm_name(k.split("node_modules/")[-1])
                out["lock:" + name] = out.get("lock:" + name, "") + str(v.get("version"))
    return out


def spec_changes(a, b):
    return {k for k in set(a) | set(b) if a.get(k) != b.get(k)}


HOOK_KEY = re.compile(r"""^\s*["']?([\w .:-]+?)["']?\s*[:=]\s*[\{\[\(]\s*$""")


def hook_lines(text):
    """Multiset of (parent keys, stripped line) for every code line of a hooks file."""
    from collections import Counter
    out, stack = Counter(), []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        out[(tuple(k for _, k in stack), line)] += 1
        m = HOOK_KEY.match(raw)
        if m:
            stack.append((indent, m.group(1)))
    return out


def hook_net_changes(repo, base, head):
    """Net changed hook lines as 'parent / keys :: line'. A line that only moved
    (same parent keys, possibly in another hooks file) cancels out."""
    def counter(rev):
        from collections import Counter
        c = Counter()
        for f in HOOKS_FILES:
            c.update(hook_lines(show(repo, rev, f)))
        return c
    a, b = counter(base), counter(head)
    net = list((b - a).elements()) + list((a - b).elements())
    return [" / ".join(ctx) + " :: " + line for ctx, line in net]


def manifest_changes(repo, base, head):
    """What the shared manifests changed between base and head."""
    def added_lines(path, sign="+"):
        raw = git(["diff", "-U0", f"{base}..{head}", "--", path], repo)
        return [ln[1:] for ln in raw.splitlines()
                if ln.startswith(sign) and not ln.startswith(sign * 3)]
    hooks = hook_net_changes(repo, base, head)
    a_py, a_pin = py_specs(show(repo, base, PY_DEPS))
    b_py, b_pin = py_specs(show(repo, head, PY_DEPS))
    py = spec_changes(a_py, b_py)
    pin = a_pin != b_pin or "frappe" in py
    fe_a = js_specs(show(repo, base, FE_DEPS[0]), show(repo, base, FE_DEPS[1]))
    fe_b = js_specs(show(repo, head, FE_DEPS[0]), show(repo, head, FE_DEPS[1]))
    fe = {k.replace("lock:", "") for k in spec_changes(fe_a, fe_b)}
    return {"patches": [ln.strip() for ln in added_lines(PATCHES) if ln.strip()],
            "hooks": hooks, "py": py, "fe": fe, "frappe_pin": pin}


def dotted_terms(globs):
    terms = set()
    for g in globs or []:
        prefix = re.split(r"[*?\[]", g)[0]
        prefix = re.sub(r"\.py$", "", prefix).strip("/").replace("/", ".")
        if prefix.count(".") >= 2:
            terms.add(prefix.lower())
    return terms


def patch_match(line, patch_globs, doctypes):
    path = line.strip().replace(".", "/") + ".py"
    if Globs(patch_globs).match(path):
        return True
    flat = norm_doctype(line.replace(".", "_"))
    return any(norm_doctype(d) in flat for d in doctypes or [])


def hook_mentions(line, terms, doctypes):
    hay = line.lower()
    flat = norm_doctype(hay)
    return (any(t in hay for t in terms)
            or any(d.lower() in hay or norm_doctype(d) in flat for d in doctypes))


def manifest_class(feat, shared_edges, ch):
    """-> (class, [reasons]) for the manifest-driven changes (hooks, patches, deps)."""
    own_hit, smoke, full = [], [], []
    if ch["frappe_pin"]:
        full.append(f"{PY_DEPS} (frappe pin)")
    hooks_changed = bool(ch["hooks"])
    if hooks_changed:  # a bulk edit is judged the same way: only mentioned modules make it dirty
        terms = {t.lower() for t in feat.get("hook_terms") or []} | dotted_terms(feat.get("depends_on"))
        doctypes = [d for d in feat.get("doctypes") or [] if d.strip()]
        hit = [ln for ln in ch["hooks"] if hook_mentions(ln, terms, doctypes)]
        if hit:
            own_hit.append(f"{HOOKS}: {hit[0][:90]}")
        elif feat.get("uses") or feat.get("hook_consumer"):
            smoke.append(f"{HOOKS} (no mention of this feature; {len(ch['hooks'])} net lines; feature uses hook-registered handlers)")
    for line in ch["patches"]:
        if patch_match(line, feat.get("patch_globs"), feat.get("doctypes")):
            own_hit.append(f"{PATCHES}: {line}")
        elif any(patch_match(line, shared_edges[e].get("patch_globs"), shared_edges[e].get("doctypes"))
                 for e in edge_closure(shared_edges, feat.get("uses") or [])):
            smoke.append(f"{PATCHES}: {line} (shared edge doctype)")
    deps = {norm_name(d) for d in feat.get("deps") or []}
    stack = set(feat.get("stack") or [])
    dep_hit = sorted(deps & (ch["py"] | ch["fe"]))
    if dep_hit:
        full.append(f"deps changed: {', '.join(dep_hit)}")
    if "python" in stack and ch["py"]:
        smoke.append(f"{PY_DEPS} (python deps changed: {', '.join(sorted(ch['py'])[:4])})")
    if "frontend" in stack and ch["fe"]:
        smoke.append("frontend manifests (frontend deps changed)")
    if full:
        return "full-rerun", full
    if own_hit:
        return "dirty", own_hit
    if smoke:
        return "smoke", smoke
    return "clean", []


def age_days(date, today):
    import datetime
    if not date:
        return None
    if isinstance(date, str):
        date = datetime.date.fromisoformat(date)
    if isinstance(date, datetime.datetime):
        date = date.date()
    return (today - date).days


def analyze(reg, repo, head="HEAD", today=None):
    import datetime
    today = today or datetime.date.today()
    default_age = int(reg.get("default_max_age_days", 90))
    ignore = Globs(reg.get("ignore"))
    glob_dirty = Globs(reg.get("global_dirty"))
    unowned = {u["id"]: Globs(u.get("depends_on")) for u in reg.get("unowned") or []}
    shared = reg.get("shared") or {}
    feats = resolve(reg)
    cache, mcache, all_changed = {}, {}, {}
    results = {}
    own = {i: Globs(f.get("depends_on")) for i, f in feats.items()}
    edge = {n: Globs(s.get("paths")) for n, s in shared.items()}

    for fid, f in feats.items():
        le = f.get("last_e2e")
        base = le.get("commit") if le else None
        r = {"id": fid, "base": base, "class": "clean", "files": [], "smoke_files": [],
             "recipe": f.get("recipe"), "smoke": f.get("smoke"), "cost": f.get("cost"),
             "attested": bool(le and le.get("attested_by")), "note": None,
             "level": (le or {}).get("level"), "partial": bool((le or {}).get("partial")), "stale": None}
        if le and (f.get("max_age_days") or f.get("cost") == "L"):
            limit = int(f.get("max_age_days") or default_age)
            days = age_days(le.get("date"), today)
            if days is not None and days > limit:
                r["stale"] = f"last e2e {days} days ago (max_age_days {limit})"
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
        if base not in mcache:
            mcache[base] = manifest_changes(repo, base, head)
        mcls, mwhy = manifest_class(f, shared, mcache[base])
        if mcls == "full-rerun":
            r["class"], r["files"] = "full-rerun", mwhy
            continue
        dirty, smoke = [], []
        for p, k in changed.items():
            if own[fid].match(p):
                (smoke if k == "rename" else dirty).append(p)
        pglob = Globs(f.get("parent_depends_on"))
        smoke += [p for p in changed if pglob.match(p) and p not in dirty]
        edges = edge_closure(shared, f["uses"])
        for p in changed:
            if any(edge[e].match(p) for e in edges) and p not in dirty:
                smoke.append(p)
        if mcls == "dirty":
            dirty += mwhy
        elif mcls == "smoke":
            smoke += mwhy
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

    for uid in unowned:
        results[uid] = {"id": uid, "base": None, "class": "never-tested", "files": [], "smoke_files": [],
                        "recipe": None, "smoke": None, "cost": None, "attested": False, "level": None, "partial": False, "stale": None,
                        "note": "unowned area: no feature owns this code yet"}
    covered = Globs([g for f in feats.values() for g in (f.get("depends_on") or [])]
                    + [g for s in shared.values() for g in (s.get("paths") or [])]
                    + list(reg.get("global_dirty") or []) + MANIFESTS)
    live = [p for p in all_changed if not ignore.match(p) and not covered.match(p)]
    unowned_files = sorted(p for p in live if any(g.match(p) for g in unowned.values()))
    uncovered = sorted(p for p in live if p not in set(unowned_files))
    return results, uncovered, unowned_files


def group_top(paths):
    out = {}
    for p in paths:
        out.setdefault(p.split("/")[0], []).append(p)
    return out


def print_group(title, paths):
    print(f"\n!!! WARNING: {title} ({len(paths)} files) !!!")
    for top, ps in sorted(group_top(paths).items(), key=lambda kv: -len(kv[1])):
        sub = {}
        for p in ps:
            sub["/".join(p.split("/")[:3])] = sub.get("/".join(p.split("/")[:3]), 0) + 1
        top3 = sorted(sub.items(), key=lambda kv: -kv[1])[:4]
        print(f"  {top + '/':14} {len(ps):4}   e.g. " + ", ".join(f"{k} ({v})" for k, v in top3))


def owned(results):
    return [r for r in results.values() if not r["id"].startswith("unowned.")]


def print_row(r):
    extra = f" level={r['level']}" if r["level"] else ""
    extra += " PARTIAL" if r["partial"] else ""
    print(f"{r['id']:28} {r['class']:13} base={r['base'] or '-'}{extra}  cost={r['cost'] or '-'}")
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
    if r["stale"]:
        print(f"    WARNING stale: {r['stale']}")
    if r["class"] in ("dirty", "never-tested", "full-rerun") and r["recipe"]:
        print(f"    recipe: {r['recipe']}")
    elif r["class"] == "smoke" and (r["smoke"] or r["recipe"]):
        print(f"    smoke recipe: {r['smoke'] or r['recipe']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--registry", default=os.path.join(REPO, "scripts", "qa", "freshness", "feature_registry.yaml"))
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true",
                    help="exit 2 when changed files are uncovered or only in unowned areas")
    a = ap.parse_args(argv)
    reg = load_registry(a.registry)
    results, uncovered, unowned_files = analyze(reg, a.repo, a.head)
    own = owned(results)
    worst = max((r["class"] for r in own), key=ORDER.index)
    if a.json:
        print(json.dumps({"head": a.head, "features": list(results.values()), "uncovered": uncovered,
                          "unowned_changed": unowned_files}, indent=2))
    else:
        evidence = [r for r in own if r["base"] and not r["attested"]]
        attested = [r for r in own if r["base"] and r["attested"]]
        never = [r for r in own if not r["base"]]
        for title, rows in (("EVIDENCE-BACKED (last_e2e has an evidence path)", evidence),
                            ("ATTESTED (owner says tested; NO evidence)", attested),
                            ("NEVER TESTED (or base unreachable)", never)):
            if rows:
                print(f"== {title}")
                for r in rows:
                    print_row(r)
        nun = len(results) - len(own)
        if nun:
            print(f"\n{nun} unowned areas, all never-tested (area: unowned in the registry).")
        if unowned_files:
            print_group("changed files in UNOWNED (never-tested) areas; no feature owns them", unowned_files)
        if uncovered:
            print_group("changed files matching NO feature, edge or unowned area; registry must grow", uncovered)
        stale = [r["id"] for r in own if r["stale"]]
        if stale:
            print(f"\nWARNING: stale e2e (older than max_age_days): {', '.join(stale)}")
    if (uncovered or unowned_files) and a.strict:
        return 2
    return 0 if worst == "clean" else 1


if __name__ == "__main__":
    sys.exit(main())
