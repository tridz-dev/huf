#!/usr/bin/env python3
"""Fail on missing, duplicate or unknown icons in Frappe sidebar/workspace/doctype JSON.

Usage: python3 scripts/check_icons.py [--sprite <frappe>/frappe/public/icons/lucide/icons.svg] file.json [...]

Reads Workspace Sidebar JSON (header_icon + items[].icon), Workspace JSON (icon + indicator_color),
DocType JSON (icon). Icons are compared within each file; for one app's sidebar pass the
sidebar file and list the Home row too. Names may be written with or without the "icon-" prefix.
With --sprite, every name must exist as <symbol id="icon-NAME"> in the Lucide sprite.
"""
import argparse, json, re, sys
from collections import Counter


def norm(v):
    return re.sub(r"^icon-", "", str(v or "").strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sprite")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    known = None
    if a.sprite:
        known = set(re.findall(r'<symbol[^>]*id="icon-([^"]+)"', open(a.sprite).read()))
    bad = 0
    for f in a.files:
        docs = json.load(open(f))
        for d in docs if isinstance(docs, list) else [docs]:
            dt = d.get("doctype", "")
            rows = []  # (label, icon)
            if "header_icon" in d or dt == "Workspace Sidebar":
                rows.append(("header", d.get("header_icon")))
                rows += [(i.get("label", "?"), i.get("icon")) for i in d.get("items", []) if i.get("type", "Link") != "Section Break"]
            else:
                rows.append((d.get("name") or d.get("label") or "doc", d.get("icon")))
                if dt == "Workspace" and not d.get("indicator_color"):
                    print(f"{f}: Workspace '{d.get('name')}' has no indicator_color"); bad = 1
            for label, ic in rows:
                if not norm(ic):
                    print(f"{f}: '{label}' has no icon"); bad = 1
                elif known is not None and norm(ic) not in known:
                    print(f"{f}: '{label}' icon '{ic}' not in Lucide sprite"); bad = 1
            for ic, n in Counter(norm(i) for _, i in rows if norm(i)).items():
                if n > 1 and len(rows) > 1:
                    print(f"{f}: icon '{ic}' used {n} times"); bad = 1
    print("FAIL" if bad else "OK")
    sys.exit(bad)


main()
