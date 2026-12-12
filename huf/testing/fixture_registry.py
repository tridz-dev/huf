"""Rows made by the test factories are remembered and deleted when the test module ends.

A test that commits (or a class fixture that outlives a rollback) would otherwise leave
``TestProvider...`` / ``test-agent-...`` rows on the site. ``insert_tracked`` inserts a document
and registers it; ``cleanup_fixtures`` removes everything registered, newest first, and runs
automatically through ``unittest.addModuleCleanup`` when the module that created the rows finishes.
A row already gone (rolled back, or deleted by the test) is skipped; one still linked is retried.
"""

import unittest

import frappe

_REGISTRY: list[tuple[str, str]] = []


def track_fixture(doc):
    """Remember an inserted row so it is deleted when the test module ends."""
    if not _REGISTRY:
        try:
            unittest.addModuleCleanup(cleanup_fixtures)
        except Exception:  # a runner without module cleanups can still call cleanup_fixtures()
            pass
    _REGISTRY.append((doc.doctype, doc.name))
    return doc


def insert_tracked(doc):
    """Insert ``doc`` with permissions ignored and register it for cleanup."""
    doc.insert(ignore_permissions=True)
    return track_fixture(doc)


def cleanup_fixtures() -> int:
    """Delete every registered fixture row, newest first. Returns how many were removed."""
    pending = list(reversed(_REGISTRY))
    _REGISTRY.clear()
    removed = 0
    for _ in range(3):
        left = []
        for doctype, name in pending:
            try:
                if not frappe.db.exists(doctype, name):
                    continue
                frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, ignore_missing=True)
                removed += 1
            except Exception:
                left.append((doctype, name))
        pending = left
        if not pending:
            break
    if removed:
        frappe.db.commit()
    return removed
