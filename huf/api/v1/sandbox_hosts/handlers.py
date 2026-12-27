"""Sandbox Graph hosts: GET and POST /sandbox/graph-hosts, POST /sandbox/graph-hosts/remove.

Scope `gateways:sandbox`; the caller must also be a System Manager (the list decides where a gateway's access token may
be sent, so it is not a gateway admin's to change).
"""

from __future__ import annotations

import frappe

from huf.ai.sandbox_graph import hosts as sandbox_hosts
from huf.api.v1.context import RequestContext
from huf.api.v1.errors import AuthorizationError, ValidationError
from huf.api.v1.scopes import require_scope


def _run(context: RequestContext, fn, *args) -> dict:
	require_scope(context, "gateways:sandbox")
	try:
		return fn(*args)
	except frappe.PermissionError as exc:
		raise AuthorizationError(str(exc)) from exc
	except frappe.ValidationError as exc:
		raise ValidationError(str(exc)) from exc


def handle_list(context: RequestContext) -> dict:
	return _run(context, sandbox_hosts.list_hosts)


def handle_add(context: RequestContext) -> dict:
	return _run(context, sandbox_hosts.add_host, frappe.local.form_dict.get("host"))


def handle_remove(context: RequestContext) -> dict:
	return _run(context, sandbox_hosts.remove_host, frappe.local.form_dict.get("host"))
