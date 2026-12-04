"""Runner API (T01-PR7/PR8): register, heartbeat, describe, job protocol + admin endpoints.

The three runner endpoints are ``allow_guest`` because a runner has no Frappe session: each
request is authenticated by an HMAC signature over method, path, timestamp, nonce and body
(see ``huf.ai.runtime.runners``). They take no user id; identity is the pool-scoped token.
Dark unless site config ``huf_runner_api_enabled`` is truthy. Admin endpoints need the
``runner.manage`` capability (or System Manager).
"""

import frappe

from huf.ai.runtime import dispatcher, runners


def _verify_runner_request() -> runners.AuthContext:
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


def _require_decide_access(run_id):
	"""Run owner or System Manager only (checked again inside the dispatcher)."""
	dispatcher._assert_can_decide(run_id)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def register(capabilities=None, version=None):
	ctx = _verify_runner_request()
	return runners.register(ctx, capabilities, version)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def heartbeat():
	ctx = _verify_runner_request()
	return runners.heartbeat(ctx)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def describe():
	ctx = _verify_runner_request()
	return runners.describe(ctx)


# --------------------------------------------------------------------------
# Job protocol (T01-PR8). Every run-scoped call needs the per-claim lease_token in
# addition to the signed runner request; identity is never taken from the payload.
# --------------------------------------------------------------------------


def _verified_job_request() -> runners.AuthContext:
	ctx = _verify_runner_request()
	proto = frappe.request.headers.get(dispatcher.PROTOCOL_HEADER)
	if proto and str(proto) != str(dispatcher.PROTOCOL):
		frappe.throw("Unsupported runner protocol", dispatcher.ProtocolError)
	return ctx


@frappe.whitelist(allow_guest=True, methods=["POST"])
def claim_job(max_jobs=1, wait_s=0):
	return dispatcher.claim_job(_verified_job_request(), max_jobs, wait_s)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def renew_lease(run_id, lease_token):
	return dispatcher.renew_lease(_verified_job_request(), run_id, lease_token)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def lease_state(run_id, lease_token):
	return dispatcher.lease_state(_verified_job_request(), run_id, lease_token)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def post_events(run_id, lease_token, events, idempotency_key):
	return dispatcher.post_events(_verified_job_request(), run_id, lease_token, events, idempotency_key)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def request_tool(run_id, lease_token, call):
	return dispatcher.request_tool(_verified_job_request(), run_id, lease_token, call)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def checkpoint(run_id, lease_token, state_blob_ref):
	return dispatcher.checkpoint(_verified_job_request(), run_id, lease_token, state_blob_ref)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def lease_credential(run_id, lease_token):
	return dispatcher.lease_credential(_verified_job_request(), run_id, lease_token)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def model_completion(run_id, lease_token, request):
	"""Model proxy: HUF calls the provider for the leased run; the key never reaches the runner."""
	return dispatcher.model_completion(_verified_job_request(), run_id, lease_token, request)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def model_stream(run_id, lease_token, request):
	"""Model proxy, streamed as text/event-stream (``delta`` events, then ``done`` or ``error``)."""
	return dispatcher.model_stream(_verified_job_request(), run_id, lease_token, request)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def complete(run_id, lease_token, result, usage=None):
	return dispatcher.complete(_verified_job_request(), run_id, lease_token, result, usage)


@frappe.whitelist(methods=["POST"])
def decide_tool_call(run_id, call_id, approve):
	"""Run owner (or System Manager) approves/rejects a runner tool call awaiting approval."""
	if not dispatcher.enabled():
		frappe.throw("Not found", frappe.DoesNotExistError)
	_require_decide_access(run_id)
	return dispatcher.decide_tool_call(run_id, call_id, frappe.utils.cint(approve) == 1)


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
