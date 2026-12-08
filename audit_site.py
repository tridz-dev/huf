"""Read-only artifact snapshot for the isolated Library trial."""
from __future__ import annotations

import hashlib
import json

import frappe

SITE = "libraryhufadmin01.localhost"


def records(doctype: str, fields: list[str], filters: dict | None = None) -> list[dict]:
    if not frappe.db.exists("DocType", doctype):
        return []
    return frappe.get_all(doctype, filters=filters or {}, fields=fields, order_by="name asc")


def main() -> None:
    frappe.init(site=SITE)
    frappe.connect()
    custom_doctypes = records(
        "DocType",
        ["name", "module", "istable", "custom"],
        {"custom": 1},
    )
    reports = records(
        "Report",
        ["name", "report_name", "report_type", "ref_doctype", "is_standard"],
        {"is_standard": "No"},
    )
    workspaces = records(
        "Workspace",
        ["name", "label", "title", "module", "is_standard"],
        {"is_standard": "No"},
    )
    apps = records("Studio App", ["name", "app_name", "app_title"])
    approvals = records(
        "Huf DeskAI Action Approval",
        ["name", "status", "action_kind", "created_by", "creation"],
    )
    library_doctypes = [
        name
        for name in ("Book", "Borrower", "Book Loan", "Library Loan", "Loan")
        if frappe.db.exists("DocType", name)
    ]
    snapshot = {
        "custom_doctypes": custom_doctypes,
        "reports": reports,
        "workspaces": workspaces,
        "studio_apps": apps,
        "approvals": approvals,
        "library_doctypes": library_doctypes,
    }
    canonical = json.dumps(snapshot, sort_keys=True, default=str, separators=(",", ":"))
    print(json.dumps({
        "site": SITE,
        "timezone": frappe.db.get_single_value("System Settings", "time_zone"),
        "counts": {key: len(value) for key, value in snapshot.items()},
        "snapshot": snapshot,
        "sha256": hashlib.sha256(canonical.encode()).hexdigest(),
    }, indent=2, default=str))
    frappe.destroy()


if __name__ == "__main__":
    main()
