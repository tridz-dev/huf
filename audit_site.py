"""Read-only artifact and conversation snapshot for the isolated Library trial."""
from __future__ import annotations

import hashlib
import json
import os

import frappe

BENCH = "/home/ubuntu/rts/frappe/benches/libraryhufadmin01"
SITE = "libraryhufadmin01.localhost"


def records(
    doctype: str,
    fields: list[str],
    filters: dict | None = None,
    order_by: str = "name asc",
    limit: int = 1000,
) -> list[dict]:
    if not frappe.db.exists("DocType", doctype):
        return []
    meta = frappe.get_meta(doctype)
    available = {field.fieldname for field in meta.fields}
    available.update({"name", "owner", "creation", "modified", "modified_by"})
    selected = [field for field in fields if field in available]
    valid_filters = {key: value for key, value in (filters or {}).items() if key in available}
    return frappe.get_all(
        doctype,
        filters=valid_filters,
        fields=selected,
        order_by=order_by,
        limit_page_length=limit,
    )


def main() -> None:
    os.chdir(f"{BENCH}/sites")
    frappe.init(site=SITE)
    frappe.connect()
    conversations = records(
        "Agent Conversation",
        ["name", "title", "owner", "agent", "model", "status", "last_activity"],
        order_by="creation desc",
        limit=10,
    )
    latest_conversation = conversations[0]["name"] if conversations else None
    messages = records(
        "Agent Message",
        [
            "name", "conversation", "conversation_index", "role", "kind", "content",
            "tool_name", "tool_args", "tool_status", "creation",
        ],
        {"conversation": latest_conversation} if latest_conversation else {},
        order_by="conversation_index asc",
        limit=200,
    )
    snapshot = {
        "custom_doctypes": records(
            "DocType", ["name", "module", "istable", "custom"], {"custom": 1}
        ),
        "reports": records(
            "Report",
            ["name", "report_name", "report_type", "ref_doctype", "is_standard"],
            {"is_standard": "No"},
        ),
        "workspaces": records(
            "Workspace",
            ["name", "label", "title", "module", "is_standard"],
            {"is_standard": "No"},
        ),
        "studio_apps": records("Studio App", ["name", "app_name", "app_title"]),
        "approvals": records(
            "Huf DeskAI Action Approval",
            ["name", "owner", "action_kind", "target_doctype", "status", "creation"],
        ),
        "library_doctypes": [
            name
            for name in ("Book", "Borrower", "Book Loan", "Library Loan", "Loan")
            if frappe.db.exists("DocType", name)
        ],
        "conversations": conversations,
        "messages": messages,
    }
    snapshot["timezone"] = frappe.db.get_single_value("System Settings", "time_zone")
    canonical = json.dumps(snapshot, sort_keys=True, default=str, separators=(",", ":"))
    counts = {
        key: len(value) for key, value in snapshot.items() if isinstance(value, list)
    }
    print(json.dumps({
        "site": SITE,
        "counts": counts,
        "snapshot": snapshot,
        "sha256": hashlib.sha256(canonical.encode()).hexdigest(),
    }, indent=2, default=str))
    frappe.destroy()


if __name__ == "__main__":
    main()
