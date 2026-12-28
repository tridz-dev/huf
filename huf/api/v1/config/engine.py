"""Plan/apply engine for declarative config.

`plan` computes create/update/noop (and, with `prune`, delete) per manifest without writing, and returns a
`plan_id`. `apply` plans, then writes each resource inside its own savepoint, checking the caller's permission
through the kind's applier (no `ignore_permissions` on the resource). With `atomic`, any failure rolls back
the whole batch.

Order: local writes first (dependencies before dependents), then items that reach a third party
(`Applier.external`), then prune deletes in reverse order. An external item runs only if every local item
succeeded. A request may name a `bundle`; the `Huf Config Resource` ledger records it, `prune` removes what the
bundle no longer lists, and every apply that changes something writes a `Huf Config Revision`. A resource another
bundle owns is an `owned_by_other_bundle` error unless the request sends `takeover` (the item then names
`takeover_from`).

While the writes run, `declared(kind)` lists the request's manifests of that kind that planned without an error, so a
check that runs during a write can count a resource the same request creates later (a Flow's publish check accepts a
WhatsAppTemplate the bundle submits after it, because external items run last).
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

import frappe

from huf.ai.events import producers as events
from huf.ai.gateway_parts import setup_hold
from huf.api.v1.config import atomic_report, differ, ledger, revisions, saved_plans, unchanged
from huf.api.v1.config.appliers import APPLY_ORDER, get_applier, supported_kinds
from huf.api.v1.config.appliers.base import REF_DOCTYPES
from huf.api.v1.config.errors import BundleBusyError, BundleOwnershipError, PlanStaleError, RevisionConflictError
from huf.api.v1.config.options import PlanOptions
from huf.api.v1.errors import ValidationError

LEDGER = ledger.LEDGER
record_name = ledger.record_name
WRITE_ACTIONS = ("create", "update", "delete", "unlink")
BUNDLE_LOCK_SECONDS = 300
_DECLARED: ContextVar[tuple] = ContextVar("huf_config_declared", default=())


def declared(kind: str) -> list:
	"""Manifests of `kind` in the apply that is writing now (planned without an error); empty outside an apply."""
	return [m for m in _DECLARED.get() if m.kind == kind]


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
	"""Local kinds in dependency order, then external ones."""
	return sorted(
		manifests, key=lambda m: (bool(get_applier(m.kind).external), APPLY_ORDER.index(m.kind), m.index)
	)


def _error(exc: Exception) -> dict:
	if isinstance(exc, frappe.PermissionError):
		return {"code": "authorization_failed", "message": "Not permitted."}
	if isinstance(exc, frappe.DuplicateEntryError):
		return {"code": "conflict", "message": "A record with this name already exists."}
	if isinstance(exc, ValidationError) and exc.code != ValidationError.code:
		return {"code": exc.code, "message": str(exc)}  # a coded refusal such as secret_ref_expired
	if isinstance(exc, (frappe.ValidationError, ValidationError)):
		text = frappe.utils.strip_html(str(exc)).strip() or "The request was invalid."
		return {"code": "validation_error", "message": text}
	if isinstance(exc, frappe.DoesNotExistError):
		return {"code": "not_found", "message": "A referenced record was not found."}
	frappe.log_error(title="Huf config apply failed")
	return {"code": "internal_error", "message": "Unexpected error while applying this resource."}


def _check_owner(m, item: dict, opts: PlanOptions) -> None:
	"""Refuse a resource another bundle owns unless the request sends `takeover` (Q-49b)."""
	owner = ledger.bundle_of(m.kind, m.name) if opts.bundle else ""
	if not owner or owner == opts.bundle:
		return
	if not opts.takeover:
		raise BundleOwnershipError(
			f"{m.kind} '{m.name}' belongs to bundle '{owner}'. Send takeover to move it to '{opts.bundle}'."
		)
	item["takeover_from"] = owner


def _plan_item(m, manifest_keys: set, opts: PlanOptions | None = None) -> dict:
	opts = opts or PlanOptions()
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
	if applier.external:
		item["external"] = True
	try:
		_check_owner(m, item, opts)
		same = None if opts.full_check else unchanged.unchanged(m, applier, new_hash, manifest_keys)
		if same:
			item.update(same, unchanged=True)
			return item
		for ref_kind, ref_doctype, ref_name in applier.references(m):
			if (ref_kind, ref_name) not in manifest_keys and not frappe.db.exists(ref_doctype, ref_name):
				raise ValidationError(f"Referenced {ref_doctype} '{ref_name}' does not exist.")
		applier.prepare(m)
		found = applier.issues(m, manifest_keys)
		if found:
			item["issues"] = found
			problems = [i for i in found if i.get("severity") == "error"]
			if problems:
				raise ValidationError(
					"; ".join(i["message"] for i in problems[:3]) + (f" (and {len(problems) - 3} more)" if len(problems) > 3 else "")
				)
		docname = applier.locate_manifest(m)
		if docname:
			item.update(docname=docname, doctype=applier.doctype_for(docname))
			live = frappe.get_doc(item["doctype"], docname)
			if not applier.check_permission("read", m, live):
				raise frappe.PermissionError
			item["live_modified"] = str(live.get("modified") or "")
			changes = applier.diff(live, m)
			changes += applier.extra_changes(live, m, ledger.stored_hash(m.kind, m.name), new_hash)
			if changes:
				if not applier.check_permission("write", m, live):
					raise frappe.PermissionError
				item.update(action="update", changes=changes)
		else:
			if not applier.check_permission("create", m):
				raise frappe.PermissionError
			item.update(action="create", changes=applier.create_changes(m))
	except Exception as exc:
		item.update(action="error", error=_error(exc))
	return item


def _prune_items(opts: PlanOptions, manifest_keys: set) -> list[dict]:
	"""Resources the ledger holds under the bundle that the request no longer lists."""
	rows = [r for r in ledger.in_bundle(opts.bundle) if (r["kind"], r["resource_name"]) not in manifest_keys]
	rows.sort(key=lambda r: (-(APPLY_ORDER.index(r["kind"]) if r["kind"] in APPLY_ORDER else -1), r["resource_name"]))
	items = []
	for row in rows:
		applier = get_applier(row["kind"])
		item = {
			"kind": row["kind"],
			"name": row["resource_name"],
			"doctype": row["doctype_name"],
			"docname": row["docname"],
			"hash": None,
			"action": "delete",
			"changes": [],
			"reason": "recorded under this bundle and absent from the request",
		}
		if applier is None:
			item.update(action="error", error={"code": "validation_error",
				"message": f"Kind '{row['kind']}' is no longer supported and cannot be pruned."})
		elif applier.external and not opts.prune_external:
			item.update(action="unlink", external=True,
				reason="external resource: stops being managed, not deleted (send prune_external to delete it)")
		else:
			if applier.external:
				item["external"] = True
			try:
				if frappe.db.exists(applier.doctype_for(row["docname"]), row["docname"]):
					live = frappe.get_doc(applier.doctype_for(row["docname"]), row["docname"])
					item["live_modified"] = str(live.get("modified") or "")
					if not applier.check_permission("delete", None, live):
						raise frappe.PermissionError
				else:
					item["reason"] = "already gone; only the ledger entry is removed"
			except Exception as exc:
				item.update(action="error", error=_error(exc))
		items.append(item)
	return items


def _summary(items: list[dict], prune: bool) -> dict:
	counts = {"create": 0, "update": 0, "noop": 0, "error": 0}
	if prune:
		counts["delete"] = 0
	for item in items:
		counts[item["action"]] = counts.get(item["action"], 0) + 1
	return counts


def plan(manifests, opts: PlanOptions | None = None, *, save: bool = True) -> dict:
	"""Diff the manifests against live state. Writes nothing to the database; keeps the request for `plan_id`."""
	opts = opts or PlanOptions()
	validate_manifests(manifests)
	keys = {m.key for m in manifests}
	items = [_plan_item(m, keys, opts) for m in _ordered(manifests)]
	if opts.prune:
		items += _prune_items(opts, keys)
	summary = _summary(items, opts.prune)
	revision = revisions.current_number(opts.bundle)
	plan_id = saved_plans.fingerprint(manifests, opts, revision, items)
	if save:
		saved_plans.save(plan_id, manifests, opts)
	return {
		"plan_id": plan_id,
		"dry_run": True,
		"ok": summary["error"] == 0,
		"bundle": opts.bundle,
		"revision": revision,
		"summary": summary,
		"items": items,
	}


@contextmanager
def _bundle_lock(bundle: str | None):
	"""Serialize applies on one bundle so revision numbers and prune sets cannot interleave."""
	if not bundle:
		yield
		return
	lock = frappe.cache.lock(f"huf_cfg_bundle:{bundle}", timeout=BUNDLE_LOCK_SECONDS, blocking_timeout=10)
	if not lock.acquire():
		raise BundleBusyError()
	try:
		yield
	finally:
		try:
			lock.release()
		except Exception:
			pass  # expired or already released


def _rollback_to(savepoint: str) -> bool:
	"""Roll back to `savepoint`; False when it no longer exists (a DDL statement committed the transaction)."""
	try:
		frappe.db.rollback(save_point=savepoint)
		return True
	except Exception as exc:
		if "SAVEPOINT" in str(exc).upper():
			return False
		raise


def _run_item(item: dict, by_key: dict, opts: PlanOptions) -> None:
	"""Write one planned item. Raises on failure; the caller rolls back to its savepoint."""
	applier = get_applier(item["kind"])
	action = item["action"]
	if action == "delete":
		if frappe.db.exists(applier.doctype_for(item["docname"]), item["docname"]):
			applier.delete(item["docname"])
		ledger.remove(item["kind"], item["name"])
		return
	if action == "unlink":
		applier.unlink(item["docname"])
		ledger.remove(item["kind"], item["name"])
		return
	m = by_key[(item["kind"], item["name"])]
	if action == "create":
		outcome = applier.create(m)
	else:
		outcome = applier.update(frappe.get_doc(applier.doctype_for(item["docname"]), item["docname"]), m)
	item["docname"] = applier.docname_of(outcome, m)
	item["doctype"] = applier.doctype_for(item["docname"])
	ledger.upsert(m, item["doctype"], item["hash"], opts.bundle, applier.secret_fingerprint(m), item["docname"])
	if isinstance(outcome, dict) and outcome.get("operation_id"):
		item["status"] = "submitted"
		item["operation_id"] = outcome["operation_id"]
		events.operation_submitted(item["kind"], item["docname"], outcome["operation_id"], opts.bundle)


def apply(
	manifests, atomic: bool = False, dry_run: bool = False, opts: PlanOptions | None = None,
	*, expect_plan_id: str | None = None,
) -> dict:
	opts = opts or PlanOptions()
	if dry_run:
		return _apply(manifests, atomic, True, opts, expect_plan_id)
	with _bundle_lock(opts.bundle), setup_hold.holding(_new_inbound_names(manifests)):
		return _apply(manifests, atomic, False, opts, expect_plan_id)


def _new_inbound_names(manifests) -> list[str]:
	"""Names of resources this apply creates whose kind takes inbound traffic (held while the apply runs)."""
	names = []
	for m in manifests:
		applier = get_applier(m.kind)
		if applier is not None and applier.holds_inbound and applier.locate(m.name) is None:
			names.append(m.name)
	return names


def _apply(manifests, atomic: bool, dry_run: bool, opts: PlanOptions, expect_plan_id: str | None) -> dict:
	result = plan(manifests, opts, save=False)
	if expect_plan_id and result["plan_id"] != expect_plan_id:
		raise PlanStaleError()
	if opts.expected_revision is not None and opts.expected_revision != result["revision"]:
		raise RevisionConflictError(
			f"Bundle '{opts.bundle}' is at revision {result['revision']}, not {opts.expected_revision}.",
			details={"revision": result["revision"]},
		)
	if dry_run:
		return {**result, "applied": False, "atomic": atomic}
	result["dry_run"] = False
	by_key = {m.key: m for m in manifests}
	items = result["items"]

	if atomic and not result["ok"]:
		for item in items:
			if item["action"] in WRITE_ACTIONS:
				item["status"] = "skipped"
		return {**result, "applied": False, "atomic": True}

	if atomic:
		frappe.db.savepoint("huf_cfg_all")
	planned = tuple(by_key[key] for item in items if item["action"] != "error" and (key := (item["kind"], item["name"])) in by_key)
	token = _DECLARED.set(planned)
	try:
		failed, floor = _write_items(items, by_key, atomic, opts)
	finally:
		_DECLARED.reset(token)
	if atomic and failed:
		if not _rollback_to("huf_cfg_all"):
			floor = len(items)  # nothing left to undo
		for i, item in enumerate(items):
			if item.get("status") in ("applied", "submitted") and i >= floor:
				item["status"] = "rolled_back"
		atomic_report.mark_external_kept(items, floor, result)
		if floor:
			result["atomic_partial"] = (
				"A DataTable change commits the transaction, so items applied before it were kept. "
				"Items after it were rolled back."
			)
	applied = not failed and result["summary"]["error"] == 0
	result["ok"] = applied
	result["revision_created"] = False
	if applied and opts.bundle:
		changed = any(i["action"] in WRITE_ACTIONS for i in items)
		if revisions.should_write(opts.bundle, changed, opts.source_ref):
			written = revisions.write(opts.bundle, manifests, result["summary"], opts.source_ref, result["plan_id"])
			result.update(revision=written["revision"], revision_created=True)
			events.config_applied(opts.bundle, written["revision"], result["summary"], opts.source_ref, result["plan_id"])
	return {**result, "applied": applied, "atomic": atomic}


def _write_items(items: list[dict], by_key: dict, atomic: bool, opts: PlanOptions) -> tuple[bool, int]:
	"""Run the write items in plan order; returns (failed, floor)."""
	failed, floor = False, 0  # `floor`: the first item an atomic rollback can still undo (after the last committing kind)
	for i, item in enumerate(items):
		if item["action"] not in WRITE_ACTIONS:
			item["status"] = "failed" if item["action"] == "error" else "unchanged"
			if item["action"] == "noop" and opts.bundle and not failed:
				m = by_key[(item["kind"], item["name"])]
				ledger.adopt(m, item["doctype"], item["hash"], opts.bundle, item["docname"])
			continue
		if failed and (atomic or item.get("external") or item["action"] in ("delete", "unlink")):
			item["status"] = "skipped"
			continue
		sp = f"huf_cfg_{i}"
		frappe.db.savepoint(sp)
		try:
			_run_item(item, by_key, opts)
			item.setdefault("status", "applied")
			if get_applier(item["kind"]).commits and item["action"] in ("create", "update", "delete"):
				floor = i + 1  # the commit made everything so far permanent and dropped the savepoints
				if atomic:
					frappe.db.savepoint("huf_cfg_all")
		except Exception as exc:
			if get_applier(item["kind"]).commits:
				floor = i + 1  # a failed DDL item may already have committed what came before it
			_rollback_to(sp)
			item.update(status="failed", error=_error(exc))
			failed = True
	return failed, floor


__all__ = ["REF_DOCTYPES", "apply", "plan", "record_name", "validate_manifests"]
