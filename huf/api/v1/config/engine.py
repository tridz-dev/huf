"""Plan/apply engine for declarative config.

`plan` computes create/update/noop per manifest without writing. `apply`
plans, then writes each resource inside its own savepoint using the
caller's permissions. With `atomic`, any failure rolls back the whole batch.
The `Huf Config Resource` ledger records the content hash of what was applied.
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import differ
from huf.api.v1.config.appliers import APPLY_ORDER, get_applier, supported_kinds
from huf.api.v1.config.appliers.base import REF_DOCTYPES
from huf.api.v1.errors import ValidationError

LEDGER = "Huf Config Resource"


def record_name(kind: str, name: str) -> str:
	return f"{kind}-{name}"


def validate_manifests(manifests) -> None:
	"""Shape-check every manifest against its kind's applier (no database access)."""
	for m in manifests:
		applier = get_applier(m.kind)
		if applier is None:
			raise ValidationError(
				f"{m.label}: unsupported kind '{m.kind}'. Supported kinds: {', '.join(supported_kinds())}."
			)
		applier.validate(m)


def _ordered(manifests):
	return sorted(manifests, key=lambda m: (APPLY_ORDER.index(m.kind), m.index))


def _error(exc: Exception) -> dict:
	if isinstance(exc, frappe.PermissionError):
		return {"code": "authorization_failed", "message": "Not permitted."}
	if isinstance(exc, frappe.DuplicateEntryError):
		return {"code": "conflict", "message": "A record with this name already exists."}
	if isinstance(exc, (frappe.ValidationError, ValidationError)):
		text = frappe.utils.strip_html(str(exc)).strip() or "The request was invalid."
		return {"code": "validation_error", "message": text}
	if isinstance(exc, frappe.DoesNotExistError):
		return {"code": "not_found", "message": "A referenced record was not found."}
	frappe.log_error(title="Huf config apply failed")
	return {"code": "internal_error", "message": "Unexpected error while applying this resource."}


def _plan_item(m, manifest_keys: set) -> dict:
	applier = get_applier(m.kind)
	new_hash = differ.content_hash(m.kind, m.name, m.spec)
	item = {
		"kind": m.kind,
		"name": m.name,
		"doctype": applier.doctype,
		"docname": m.name,
		"hash": new_hash,
		"action": "noop",
		"changes": [],
	}
	try:
		for ref_kind, ref_doctype, ref_name in applier.references(m):
			if (ref_kind, ref_name) not in manifest_keys and not frappe.db.exists(ref_doctype, ref_name):
				raise ValidationError(f"Referenced {ref_doctype} '{ref_name}' does not exist.")
		applier.prepare(m)
		if frappe.db.exists(applier.doctype, m.name):
			if not frappe.has_permission(applier.doctype, "read", doc=m.name):
				raise frappe.PermissionError
			live = frappe.get_doc(applier.doctype, m.name)
			changes = applier.diff(live, m)
			stored = frappe.db.get_value(LEDGER, record_name(m.kind, m.name), "content_hash")
			changes += applier.extra_changes(live, m, stored, new_hash)
			if changes:
				if not frappe.has_permission(applier.doctype, "write", doc=live):
					raise frappe.PermissionError
				item.update(action="update", changes=changes)
		else:
			if not frappe.has_permission(applier.doctype, "create"):
				raise frappe.PermissionError
			item.update(action="create", changes=applier.create_changes(m))
	except Exception as exc:
		item.update(action="error", error=_error(exc))
	return item


def _summary(items: list[dict]) -> dict:
	counts = {"create": 0, "update": 0, "noop": 0, "error": 0}
	for item in items:
		counts[item["action"]] = counts.get(item["action"], 0) + 1
	return counts


def plan(manifests) -> dict:
	validate_manifests(manifests)
	keys = {m.key for m in manifests}
	items = [_plan_item(m, keys) for m in _ordered(manifests)]
	summary = _summary(items)
	return {"dry_run": True, "ok": summary["error"] == 0, "summary": summary, "items": items}


def _ledger_upsert(m, applier, new_hash: str) -> None:
	name = record_name(m.kind, m.name)
	values = {
		"content_hash": new_hash,
		"doctype_name": applier.doctype,
		"docname": m.name,
		"applied_by": frappe.session.user,
		"applied_at": frappe.utils.now_datetime(),
	}
	if frappe.db.exists(LEDGER, name):
		doc = frappe.get_doc(LEDGER, name)
		doc.update(values)
		doc.save()
	else:
		frappe.get_doc({"doctype": LEDGER, "kind": m.kind, "resource_name": m.name, **values}).insert()


def apply(manifests, atomic: bool = False, dry_run: bool = False) -> dict:
	result = plan(manifests)
	if dry_run:
		return {**result, "applied": False, "atomic": atomic}
	result["dry_run"] = False
	by_key = {m.key: m for m in manifests}
	items = result["items"]

	if atomic and not result["ok"]:
		for item in items:
			if item["action"] in ("create", "update"):
				item["status"] = "skipped"
		return {**result, "applied": False, "atomic": True}

	if atomic:
		frappe.db.savepoint("huf_cfg_all")
	failed = False
	for i, item in enumerate(items):
		if item["action"] not in ("create", "update"):
			item["status"] = "failed" if item["action"] == "error" else "unchanged"
			continue
		if failed and atomic:
			item["status"] = "skipped"
			continue
		m = by_key[(item["kind"], item["name"])]
		applier = get_applier(m.kind)
		sp = f"huf_cfg_{i}"
		frappe.db.savepoint(sp)
		try:
			if item["action"] == "create":
				applier.create(m)
			else:
				applier.update(frappe.get_doc(applier.doctype, m.name), m)
			_ledger_upsert(m, applier, item["hash"])
			item["status"] = "applied"
		except Exception as exc:
			frappe.db.rollback(save_point=sp)
			item.update(status="failed", error=_error(exc))
			failed = True
	if atomic and failed:
		frappe.db.rollback(save_point="huf_cfg_all")
		for item in items:
			if item.get("status") == "applied":
				item["status"] = "rolled_back"
	applied = not failed and result["summary"]["error"] == 0
	result["ok"] = applied
	return {**result, "applied": applied, "atomic": atomic}


__all__ = ["REF_DOCTYPES", "apply", "plan", "record_name", "validate_manifests"]
