"""The `Huf Config Resource` ledger: which resources the engine applied, under which bundle, with what hash.

The ledger is the engine's own bookkeeping, not the caller's resource, so it is written with
`ignore_permissions` after the applier's `check_permission` has passed. That is what lets a role limited to
one capability (and no access to this DocType) apply the kinds it is allowed to manage.
"""

from __future__ import annotations

import frappe

LEDGER = "Huf Config Resource"


def record_name(kind: str, name: str) -> str:
	return f"{kind}-{name}"


def stored_hash(kind: str, name: str) -> str | None:
	return frappe.db.get_value(LEDGER, record_name(kind, name), "content_hash")


def stored_secret(kind: str, name: str) -> str | None:
	"""Fingerprint of the secret reference last delivered to this resource (never a secret itself)."""
	return frappe.db.get_value(LEDGER, record_name(kind, name), "secret_hash")


def bundle_of(kind: str, name: str) -> str:
	"""The bundle that owns this resource ("" when none, or when the engine never applied it)."""
	return frappe.db.get_value(LEDGER, record_name(kind, name), "bundle") or ""


def docname_of(kind: str, name: str) -> str | None:
	"""The document name recorded for a manifest (differs from the manifest name for generated names)."""
	return frappe.db.get_value(LEDGER, record_name(kind, name), "docname")


def upsert(
	manifest, doctype: str, new_hash: str, bundle: str | None, secret_hash: str | None = None, docname: str | None = None
) -> None:
	name = record_name(manifest.kind, manifest.name)
	values = {
		"content_hash": new_hash,
		"doctype_name": doctype,
		"docname": docname or manifest.name,
		# an unbundled apply leaves the owner as it is; a bundled one is only reached for its own or a taken-over resource
		"bundle": bundle or bundle_of(manifest.kind, manifest.name),
		"applied_by": frappe.session.user,
		"applied_at": frappe.utils.now_datetime(),
	}
	if secret_hash:  # a manifest that no longer names a reference keeps the delivered secret and its fingerprint
		values["secret_hash"] = secret_hash
	if frappe.db.exists(LEDGER, name):
		doc = frappe.get_doc(LEDGER, name)
		doc.update(values)
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc(
			{"doctype": LEDGER, "kind": manifest.kind, "resource_name": manifest.name, **values}
		).insert(ignore_permissions=True)


def adopt(manifest, doctype: str, new_hash: str, bundle: str, docname: str | None = None) -> None:
	"""Record an unchanged resource under the bundle, so a later prune knows it belongs there."""
	if frappe.db.get_value(LEDGER, record_name(manifest.kind, manifest.name), "bundle") != bundle:
		upsert(manifest, doctype, new_hash, bundle, docname=docname)


def remove(kind: str, name: str) -> None:
	record = record_name(kind, name)
	if frappe.db.exists(LEDGER, record):
		frappe.delete_doc(LEDGER, record, ignore_permissions=True, force=True)


def in_bundle(bundle: str) -> list[dict]:
	return frappe.get_all(
		LEDGER,
		filters={"bundle": bundle},
		fields=["kind", "resource_name", "doctype_name", "docname", "content_hash", "applied_by", "applied_at"],
		order_by="kind asc, resource_name asc",
		limit=10_000,
	)
