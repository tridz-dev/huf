"""Declarative config endpoints: POST /config/plan and POST /config/apply.

Both require the `config:apply` credential scope; every write additionally
runs under the caller's own Frappe permissions (no `ignore_permissions`).
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import engine, schemas
from huf.api.v1.context import RequestContext
from huf.api.v1.scopes import require_scope


def handle_plan(context: RequestContext) -> dict:
	"""POST /config/plan - diff a manifest against live state; writes nothing."""
	require_scope(context, "config:apply")
	manifests, _options = schemas.parse_request(frappe.local.form_dict)
	return engine.plan(manifests)


def handle_apply(context: RequestContext) -> dict:
	"""POST /config/apply - idempotently apply a manifest (`dry_run`, `atomic` options)."""
	require_scope(context, "config:apply")
	manifests, options = schemas.parse_request(frappe.local.form_dict)
	return engine.apply(manifests, atomic=options["atomic"], dry_run=options["dry_run"])
