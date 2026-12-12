"""Shared test helpers for huf.ai.decision.tests."""

from __future__ import annotations

from contextlib import contextmanager

import frappe


def make_user_unthrottled(*args, **kwargs):
	"""``make_user`` with ``User.before_insert``'s ``throttle_user_creation`` bypassed.

	The decision test package creates a handful of throwaway Users per test class
	(capability tiers, one-off users for permission/role-mismatch cases); running the
	whole package back to back trips the default 60-Users-per-60s site limit
	(``frappe.core.doctype.user.user.throttle_user_creation``) well before any of that
	is actually abusive. ``frappe.flags.in_import`` is the one condition that function
	already checks to skip itself (bulk-import tooling hits the same limit legitimately),
	so tests borrow that flag rather than mutating site config.
	"""
	previous = frappe.flags.in_import
	frappe.flags.in_import = True
	try:
		from huf.testing.factories import make_user as make_user_impl
		return make_user_impl(*args, **kwargs)
	finally:
		frappe.flags.in_import = previous


@contextmanager
def unthrottled_users():
	"""Skip ``throttle_user_creation`` for direct ``User`` inserts inside the block."""
	previous = frappe.flags.in_import
	frappe.flags.in_import = True
	try:
		yield
	finally:
		frappe.flags.in_import = previous


def purge_class_users(cls) -> None:
	"""Delete the throwaway factory Users a test class kept as class attributes.

	Class-level fixtures are committed, so ``FrappeTestCase``'s rollback does not remove
	them. Only addresses minted by ``make_user`` (``huf-factory-test-*``) are touched.
	"""
	frappe.set_user("Administrator")
	emails = {
		value for name in dir(cls) if name.endswith("_user") or name == "author"
		for value in [getattr(cls, name, None)]
		if isinstance(value, str) and value.startswith("huf-factory-test-")
	}
	for email in emails:
		for role_row in frappe.get_all("Huf User Role", filters={"user": email}, pluck="name"):
			frappe.delete_doc("Huf User Role", role_row, force=True, ignore_permissions=True, ignore_missing=True)
		frappe.delete_doc("User", email, force=True, ignore_permissions=True, ignore_missing=True)
	frappe.db.commit()


_FIXTURE_ATTRS = (
	("policy", "Decision Policy"),
	("select_policy", "Decision Policy"),
	("deployment", "Decision Deployment"),
	("decision_model", "Decision Model"),
	("family", "Decision Model Family"),
	("model_class", "Decision Model Class"),
	("ai_model", "AI Model"),
	("provider", "AI Provider"),
)


def purge_class_fixtures_if_setup_failed(cls) -> None:
	"""Class cleanup safety net: remove whatever ``setUpClass`` managed to commit.

	``tearDownClass`` is skipped when ``setUpClass`` raises part-way (a lock timeout, a
	throttle), which left committed fixture rows on the site. Register this with
	``cls.addClassCleanup`` before creating any row; every delete tolerates a missing row.
	"""
	frappe.set_user("Administrator")
	for attr, doctype in _FIXTURE_ATTRS:
		doc = cls.__dict__.get(attr) or getattr(cls, attr, None)
		name = getattr(doc, "name", None)
		if not name or not frappe.db.exists(doctype, name):
			continue
		if doctype == "Decision Policy":
			frappe.db.set_value(doctype, name, "current_version", None, update_modified=False)
			for version in frappe.get_all("Decision Policy Version", filters={"policy": name}, pluck="name"):
				frappe.delete_doc("Decision Policy Version", version, ignore_permissions=True, ignore_missing=True, force=True)
		frappe.delete_doc(doctype, name, ignore_permissions=True, ignore_missing=True, force=True)
	purge_class_users(cls)


def purge_agent_run_tree(run) -> None:
	"""Delete an ``Agent Run`` and the Conversation, Agent, AI Model and AI Provider ``make_agent_run`` minted for it.

	Tests that commit (to share a row across connections) outlive the class rollback, so the
	whole tree has to be removed by hand. Every delete tolerates a row that is already gone.
	"""
	frappe.set_user("Administrator")
	linked = {
		doctype: frappe.db.get_value("Agent Run", run.name, field)
		for doctype, field in (
			("Agent Conversation", "conversation"),
			("Agent", "agent"),
			("AI Model", "model"),
			("AI Provider", "provider"),
		)
	}
	frappe.delete_doc("Agent Run", run.name, ignore_permissions=True, ignore_missing=True, force=True)
	for doctype, name in linked.items():
		if name:
			frappe.delete_doc(doctype, name, ignore_permissions=True, ignore_missing=True, force=True)
	frappe.db.commit()
