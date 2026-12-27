"""Declarative config endpoints: POST /config/plan and POST /config/apply.

Both require the `config:apply` credential scope; every write additionally
runs under the caller's own Frappe permissions (no `ignore_permissions`).

Besides the manifests, a request may carry `bundle`, `prune`, `prune_external`, `source_ref`,
`expected_revision` and `takeover` (see `huf.api.v1.config.options`). `plan` returns a `plan_id`; `apply` takes either
manifests or a `plan_id` from an earlier plan.
"""

from __future__ import annotations

import frappe

from huf.api import idempotency
from huf.api.v1.config import engine, options, saved_plans, schemas
from huf.api.v1.context import RequestContext
from huf.api.v1.errors import ValidationError
from huf.api.v1.scopes import require_scope


def handle_plan(context: RequestContext) -> dict:
	"""POST /config/plan - diff a manifest against live state; writes nothing, returns a `plan_id`."""
	require_scope(context, "config:apply")
	form = frappe.local.form_dict
	manifests, _options = schemas.parse_request(form)
	return engine.plan(manifests, options.parse_options(form, manifests))


def _apply_saved(form, atomic: bool, dry_run: bool) -> dict:
	"""Apply exactly the plan the caller reviewed; `409 plan_stale` if live state moved since."""
	plan_id = form.get("plan_id") or form.get("planId")
	extra = [k for k in ("manifests", "manifest", "yaml", "bundle", "prune", "prune_external", "pruneExternal",
		"source_ref", "sourceRef", "expected_revision", "expectedRevision", "takeover", "takeOver") if form.get(k) is not None]
	if extra:
		raise ValidationError(f"A plan_id replaces the request body; do not also send: {', '.join(extra)}.")
	manifests, opts = saved_plans.load(plan_id)
	return engine.apply(manifests, atomic=atomic, dry_run=dry_run, opts=opts, expect_plan_id=plan_id)


def handle_apply(context: RequestContext) -> dict:
	"""POST /config/apply - idempotently apply a manifest (`dry_run`, `atomic`) or a saved `plan_id`.

	With an `Idempotency-Key` header, a retry of the same request replays the first result and a different
	request under the same key is a 409 (see `huf.api.idempotency`).
	"""
	require_scope(context, "config:apply")
	form = frappe.local.form_dict
	if form.get("plan_id") or form.get("planId"):
		flags = {"atomic": schemas._as_bool(form.get("atomic")), "dry_run": schemas._as_bool(form.get("dry_run"))}

		def apply() -> dict:
			return _apply_saved(form, **flags)
	else:
		manifests, flags = schemas.parse_request(form)
		opts = options.parse_options(form, manifests)

		def apply() -> dict:
			return engine.apply(manifests, atomic=flags["atomic"], dry_run=flags["dry_run"], opts=opts)

	key = idempotency.read_key()
	if not key:
		return apply()
	return idempotency.run_idempotent(
		user=context.user,
		credential=context.credential_id or "",
		route="config.apply",
		key=key,
		body=dict(form),
		fn=apply,
		replay_header=True,
	)
