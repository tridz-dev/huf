"""Runner API (T01-PR7): register, heartbeat, describe + admin create/rotate/revoke/list.

The three runner endpoints are ``allow_guest`` because a runner has no Frappe session: each
request is authenticated by an HMAC signature over method, path, timestamp, nonce and body
(see ``huf.ai.runtime.runners``). They take no user id; identity is the pool-scoped token.
Dark unless site config ``huf_runner_api_enabled`` is truthy. Admin endpoints need the
``runner.manage`` capability (or System Manager).
"""

import frappe

from huf.ai.runtime import runners


def _auth() -> runners.AuthContext:
	if not runners.enabled():
		frappe.throw("Not found", frappe.DoesNotExistError)
	req = frappe.request
	h = req.headers
	return runners.authenticate(
		h.get(runners.HEADER_TOKEN),
		h.get(runners.HEADER_TS),
		h.get(runners.HEADER_NONCE),
		h.get(runners.HEADER_SIG),
		req.method,
		req.path,
		req.get_data() or b"",
	)


def _require_manage():
	from huf.permissions import has_capability

	user = frappe.session.user
	if user == "Administrator" or "System Manager" in frappe.get_roles(user):
		return
	if not has_capability(user, "runner.manage"):
		frappe.throw("Not permitted", frappe.PermissionError)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def register(capabilities=None, version=None):
	ctx = _auth()
	return runners.register(ctx, capabilities, version)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def heartbeat():
	ctx = _auth()
	return runners.heartbeat(ctx)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def describe():
	ctx = _auth()
	return runners.describe(ctx)


@frappe.whitelist(methods=["POST"])
def create_runner(runner_name, pool, kind="Process", ttl_days=None):
	"""Returns the token once; it is not retrievable afterwards."""
	_require_manage()
	return runners.create_runner(runner_name, pool, kind, int(ttl_days) if ttl_days else None)


@frappe.whitelist(methods=["POST"])
def rotate_token(runner, overlap_hours=24):
	_require_manage()
	return runners.rotate_token(runner, int(overlap_hours))


@frappe.whitelist(methods=["POST"])
def revoke_runner(runner):
	_require_manage()
	return {"revoked_tokens": runners.revoke_runner(runner)}


@frappe.whitelist()
def list_runners():
	_require_manage()
	return runners.list_runners()
