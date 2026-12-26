"""Bundle and kind discovery handlers (routes in `registry_config.py`) for declarative config.

GET /config/kinds                                  every kind with its JSON Schema
GET /config/bundles                                bundles with their current revision
GET /config/bundles/{bundle}                       current revision and the resources recorded under it
GET /config/bundles/{bundle}/revisions             revision history, newest first
GET /config/bundles/{bundle}/revisions/{revision}  one revision with the manifests that were applied

Rolling back is applying an earlier revision's manifests again. A bundle name may contain `/`.
"""

from __future__ import annotations

import frappe

from huf.api.v1.config import kind_schemas, options, revisions
from huf.api.v1.context import RequestContext
from huf.api.v1.errors import AuthorizationError, ValidationError
from huf.api.v1.scopes import require_scope


def _can_read(user: str) -> bool:
	"""Revisions are readable by whoever may read the DocType, or manage integrations (the service role)."""
	from huf.permissions import has_capability

	return bool(frappe.has_permission(revisions.REVISION, "read") or has_capability(user, "system.integrations.manage"))


def _guard(context: RequestContext) -> None:
	require_scope(context, "config:apply")
	if not _can_read(context.user):
		raise AuthorizationError()


def _page() -> tuple[int, int]:
	form = frappe.local.form_dict
	try:
		limit = int(form.get("limit") or 20)
		offset = int(form.get("offset") or 0)
	except (TypeError, ValueError) as exc:
		raise ValidationError("limit and offset must be integers.") from exc
	return max(1, min(limit, 100)), max(0, offset)


def handle_kinds(context: RequestContext) -> dict:
	require_scope(context, "config:apply")
	return {"kinds": kind_schemas.describe_kinds()}


def handle_list_bundles(context: RequestContext) -> dict:
	_guard(context)
	return {"bundles": revisions.list_bundles()}


def handle_get_bundle(context: RequestContext, bundle: str) -> dict:
	_guard(context)
	return revisions.bundle_state(options.check_bundle_name(bundle))


def handle_list_revisions(context: RequestContext, bundle: str) -> dict:
	_guard(context)
	limit, offset = _page()
	return {"bundle": options.check_bundle_name(bundle), "revisions": revisions.list_revisions(bundle, limit, offset)}


def handle_get_revision(context: RequestContext, bundle: str, revision: str) -> dict:
	_guard(context)
	if not str(revision).isdigit():
		raise ValidationError("revision must be a number.")
	return {"bundle": options.check_bundle_name(bundle), **revisions.get_revision(bundle, int(revision))}
