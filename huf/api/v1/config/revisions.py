"""Bundle revisions: an append-only history of what each apply wrote (`Huf Config Revision`).

A revision keeps the manifests that were applied, so "roll back to revision n" is "apply revision n's
manifests again". A revision is written when an apply changes something, when the caller's `source_ref`
differs from the latest revision's, and for a bundle's first apply. An apply that changes nothing and
comes from the same source does not add a revision.
"""

from __future__ import annotations

import hashlib
import json

import frappe

from huf.api.v1.config import ledger
from huf.api.v1.errors import NotFoundError

REVISION = "Huf Config Revision"
_LIST_FIELDS = [
	"name", "bundle", "revision", "source_ref", "applied_by", "applied_at", "plan_id",
	"manifests_hash", "resource_count", "summary",
]


def manifests_hash(manifests) -> str:
	raw = sorted((m.to_raw() for m in manifests), key=lambda r: (r["kind"], r["metadata"]["name"]))
	return hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def latest(bundle: str) -> dict | None:
	rows = frappe.get_all(REVISION, filters={"bundle": bundle}, fields=_LIST_FIELDS, order_by="revision desc", limit=1)
	return _public(rows[0]) if rows else None


def current_number(bundle: str | None) -> int:
	if not bundle:
		return 0
	top = latest(bundle)
	return top["revision"] if top else 0


def _public(row: dict) -> dict:
	out = {k: row.get(k) for k in _LIST_FIELDS if k != "name"}
	summary = row.get("summary")
	out["summary"] = json.loads(summary) if isinstance(summary, str) and summary else (summary or {})
	return out


def should_write(bundle: str, changed: bool, source_ref: str | None) -> bool:
	top = latest(bundle)
	return top is None or changed or (source_ref or None) != (top.get("source_ref") or None)


def write(bundle: str, manifests, summary: dict, source_ref: str | None, plan_id: str | None) -> dict:
	number = current_number(bundle) + 1
	resources = len(manifests)
	doc = frappe.get_doc(
		{
			"doctype": REVISION,
			"bundle": bundle,
			"revision": number,
			"source_ref": source_ref or "",
			"applied_by": frappe.session.user,
			"applied_at": frappe.utils.now_datetime(),
			"plan_id": plan_id or "",
			"manifests_hash": manifests_hash(manifests),
			"resource_count": resources,
			"summary": json.dumps(summary, sort_keys=True),
			"manifests": json.dumps([m.to_raw() for m in sorted(manifests, key=lambda m: m.index)], default=str),
		}
	)
	doc.insert(ignore_permissions=True)  # engine bookkeeping; see ledger.py
	return {"revision": number, "name": doc.name}


def list_revisions(bundle: str, limit: int = 20, offset: int = 0) -> list[dict]:
	rows = frappe.get_all(
		REVISION, filters={"bundle": bundle}, fields=_LIST_FIELDS,
		order_by="revision desc", limit_start=offset, limit=limit,
	)
	return [_public(r) for r in rows]


def get_revision(bundle: str, number: int) -> dict:
	rows = frappe.get_all(
		REVISION, filters={"bundle": bundle, "revision": number}, fields=[*_LIST_FIELDS, "manifests"], limit=1
	)
	if not rows:
		raise NotFoundError(f"Bundle '{bundle}' has no revision {number}.")
	out = _public(rows[0])
	out["manifests"] = json.loads(rows[0].get("manifests") or "[]")
	return out


def bundle_state(bundle: str) -> dict:
	"""Current revision plus the resources the ledger holds under the bundle."""
	top = latest(bundle)
	resources = ledger.in_bundle(bundle)
	if top is None and not resources:
		raise NotFoundError(f"Bundle '{bundle}' was not found.")
	return {
		"bundle": bundle,
		"revision": top["revision"] if top else 0,
		"current": top,
		"resources": [
			{
				"kind": r["kind"], "name": r["resource_name"], "doctype": r["doctype_name"],
				"docname": r["docname"], "hash": r["content_hash"],
				"applied_by": r["applied_by"], "applied_at": r["applied_at"],
			}
			for r in resources
		],
	}


def list_bundles(limit: int = 100) -> list[dict]:
	names = frappe.get_all(REVISION, fields=["bundle"], distinct=True, order_by="bundle asc", limit=limit)
	out = []
	for row in names:
		top = latest(row["bundle"])
		out.append({"bundle": row["bundle"], "revision": top["revision"], "source_ref": top["source_ref"],
			"applied_by": top["applied_by"], "applied_at": top["applied_at"], "resource_count": top["resource_count"]})
	return out
