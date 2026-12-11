"""Runner job protocol (T01-PR8): claim, lease, events, cancel, checkpoint, tool broker.

A runner (T01-PR7 identity, one pool) pulls Queued ``Agent Run`` rows of its pool, gets a
signed execution manifest (T01-PR6) plus a *per-claim lease token*, and then drives the run
only through this module. HUF keeps the canonical records (``Agent Run``,
``Agent Tool Call``), permissions, approvals, accounting and audit.

Lease token: ``<b64(payload)>.<b64(hmac)>`` over ``{run, attempt, runner, exp}`` with a key
derived from the site ``encryption_key`` (info ``huf-runner-lease-v1``). Every run-scoped call
needs it IN ADDITION to the signed runner request, and it is re-checked against the row:
status ``Started``, same ``attempt``, ``lease_owner == runner:<runner>`` and an unexpired
``lease_expires_at``. A token for run A never authorizes run B; a stale attempt is fenced.

Routing: a pool listed in site config ``huf_runner_pools`` is *runner-target*; its runs are
left Queued for a runner instead of an RQ worker, unless no runner of the pool is online and
``huf_runner_fallback_to_worker`` (default 1) allows the worker to take them.

Dark: nothing runs unless ``huf_runner_api_enabled`` is truthy.
"""

from __future__ import annotations


import frappe
from frappe.utils import add_to_date, now_datetime

from huf.ai.runtime import runners

from .core import (  # noqa: F401  (re-exported: the public module path is unchanged)
	DEFAULT_LEASE_TTL_S,
	EVENT_TYPE_RE,
	LeaseFenced,
	MAX_BATCH_BYTES,
	MAX_CLAIM_BATCH,
	MAX_CLAIM_WAIT_S,
	MAX_EVENTS_PER_BATCH,
	MAX_EVENT_BYTES,
	MAX_REF_LEN,
	MAX_RESULT_BYTES,
	PROTOCOL,
	PROTOCOL_HEADER,
	ProtocolError,
	SERVER_CONTEXT_KEYS,
	STATE_TTL_S,
	_audit,
	_b64,
	_fallback_to_worker,
	_get_json,
	_k,
	_r,
	_set_json,
	_token_exp,
	_unb64,
	check_lease,
	defer_to_runner,
	enabled,
	is_runner_pool,
	lease_key,
	lease_ttl,
	mint_lease_token,
	owner_for,
	read_lease_token,
	runner_online,
	runner_pools,
)

from .events import (  # noqa: F401  (re-exported: the public module path is unchanged)
	_parse,
	_reset_seq,
	_seq_key,
	checkpoint,
	post_events,
	validate_events,
)

from .claim import (  # noqa: F401  (re-exported: the public module path is unchanged)
	_cancel_requested,
	_candidates,
	_job,
	_try_claim,
	claim_job,
	lease_state,
	renew_lease,
)

from .broker import (  # noqa: F401  (re-exported: the public module path is unchanged)
	_agent_tool,
	_assert_can_decide,
	_call_id_ok,
	_invoke_as_run_owner,
	decide_tool_call,
	request_tool,
)

from .model_call import ProviderCallFailed, model_completion, model_stream  # noqa: F401
from .model_proxy import ModelNotAllowed, proxy_used  # noqa: F401



# --------------------------------------------------------------------------
# Scoped credential lease
# --------------------------------------------------------------------------


def pool_allows_raw_key_lease(pool_name: str | None) -> bool:
	"""Explicit per-pool opt-in; default off. The leased value is the provider's permanent key."""
	if not pool_name:
		return False
	return bool(int(frappe.db.get_value("Runtime Pool", pool_name, "allow_raw_provider_key_lease") or 0))


def lease_credential(ctx: runners.AuthContext, run_id: str, lease_token: str) -> dict:
	"""Short-lived provider credential for one run attempt (ADR 0002 (c)).

	Off unless ``huf_runner_credential_lease`` is truthy AND the runner's pool has
	``allow_raw_provider_key_lease`` set. NOTE: the value returned is the provider's permanent
	API key, not a scoped token; "short-lived" only describes how long the runner may *ask*. Valid only while the lease is live
	and the run is not cancelled; it expires with the lease (the runner must re-request after
	renewing). Every issue is audited.
	"""
	if not int(frappe.conf.get("huf_runner_credential_lease") or 0):
		raise frappe.PermissionError("Credential lease is disabled")
	row = check_lease(ctx, run_id, lease_token)
	if _cancel_requested(run_id):
		raise LeaseFenced("run cancelled")
	if not pool_allows_raw_key_lease(ctx.pool):
		_audit("credential_lease_denied", ctx, run_id, attempt=int(row.attempt))
		raise frappe.PermissionError(
			"Raw provider key lease is disabled for this runner pool. Use the HUF model proxy "
			"(huf.api.runner.model_completion / model_stream) instead."
		)
	provider = frappe.db.get_value("Agent Run", run_id, "provider") or frappe.db.get_value(
		"Agent", row.agent, "provider"
	)
	if not provider:
		raise ProtocolError("run has no provider")
	key = frappe.get_doc("AI Provider", provider).get_password("api_key", raise_exception=False)
	_audit("credential_lease", ctx, run_id, attempt=int(row.attempt), provider=provider)
	return {
		"provider": provider,
		"api_key": key,
		"expires_at": _token_exp(row.lease_expires_at),
		"attempt": int(row.attempt),
	}


# --------------------------------------------------------------------------
# Complete
# --------------------------------------------------------------------------


def _usage(usage) -> dict:
	usage = _parse(usage, "usage") or {}
	if not isinstance(usage, dict):
		raise ProtocolError("usage must be an object")
	out = {}
	for k in ("input_tokens", "output_tokens", "cached_tokens"):
		v = usage.get(k) or 0
		if not isinstance(v, int) or isinstance(v, bool) or v < 0:
			raise ProtocolError(f"{k} must be a non-negative integer")
		out[k] = v
	return out


def complete(ctx: runners.AuthContext, run_id: str, lease_token: str, result, usage=None) -> dict:
	"""Finish the attempt: Started -> Success/Failed (guarded by lease), cost via cost_calculator."""
	from huf.ai.cost_calculator import calculate_cost

	row = check_lease(ctx, run_id, lease_token)
	result = _parse(result, "result") or {}
	if not isinstance(result, dict):
		raise ProtocolError("result must be an object")
	u = _usage(usage)
	cancelled = _cancel_requested(run_id)
	ok = result.get("status", "success") == "success" and not cancelled
	output = str(result.get("output") or "")
	if len(output.encode()) > MAX_RESULT_BYTES:
		raise ProtocolError("output too large")
	if cancelled:
		from huf.ai.run_control import CANCELLED_BY_USER

		error = CANCELLED_BY_USER
	else:
		error = None if ok else str(result.get("error") or "Runner reported failure")[:2000]
	model = row.model or frappe.db.get_value("Agent", row.agent, "model") or ""
	if proxy_used(run_id):
		# HUF made (and already charged) the model calls: keep its own counters, ignore the report.
		cur = frappe.db.get_value(
			"Agent Run", run_id, ["input_tokens", "output_tokens", "cached_tokens", "cost", "cost_source"], as_dict=True
		)
		u = {k: int(cur.get(k) or 0) for k in ("input_tokens", "output_tokens", "cached_tokens")}
		cost, source = float(cur.cost or 0), cur.cost_source or "unknown"
	else:
		cost, source = calculate_cost(model, u["input_tokens"], u["output_tokens"], u["cached_tokens"])
	now = now_datetime()
	frappe.db.sql(
		"""update `tabAgent Run` set status=%s, response=%s, error_message=%s, end_time=%s,
			input_tokens=%s, output_tokens=%s, cached_tokens=%s, total_tokens=%s,
			cost=%s, cost_source=%s, lease_owner=null, lease_expires_at=null, modified=%s
		where name=%s and status='Started' and lease_owner=%s and attempt=%s""",
		(
			"Success" if ok else "Failed",
			output if ok else None,
			error,
			now,
			u["input_tokens"],
			u["output_tokens"],
			u["cached_tokens"],
			u["input_tokens"] + u["output_tokens"],
			cost,
			source if source in ("custom", "litellm") else "unknown",
			now,
			run_id,
			owner_for(ctx.runner),
			int(row.attempt),
		),
	)
	if frappe.db.get_value("Agent Run", run_id, "status") == "Started":
		raise LeaseFenced("lease lost")
	frappe.db.commit()
	_after_finish(row, ok, output)
	_audit("complete", ctx, run_id, attempt=int(row.attempt), ok=ok, cost=cost)
	return {"run_id": run_id, "status": "Success" if ok else "Failed", "cost": cost, "cost_source": source}


def _after_finish(row, ok: bool, output: str) -> None:
	"""Best-effort side effects: reply message, admission slot, lifecycle event, next drain."""
	from types import SimpleNamespace

	try:
		if ok and output and row.conversation:
			from huf.ai.conversation_manager import ConversationManager

			conv = frappe.get_doc("Agent Conversation", row.conversation)
			ConversationManager(agent_name=row.agent).add_message(
				conv, "agent", output, None, row.model, row.agent, row.name
			)
			frappe.db.commit()
	except Exception as exc:
		frappe.logger("huf").warning(f"runner reply save failed for {row.name}: {exc!s}")
	try:
		from huf.ai.runtime import admission
		from huf.ai.runtime.pools import wake_waiting

		admission.release(row.runtime_pool, row.name, row.owner or "Guest")
		wake_waiting(row.runtime_pool)
	except Exception as exc:
		frappe.logger("huf").debug(f"runner admission release failed for {row.name}: {exc!s}")
	try:
		from huf.ai.agent.integration import _emit_run_lifecycle_event

		_emit_run_lifecycle_event(
			row, SimpleNamespace(name=row.conversation), "success" if ok else "failed", user=row.owner
		)
	except Exception as exc:
		frappe.logger("huf").debug(f"runner lifecycle event failed for {row.name}: {exc!s}")


def expire_lease_now(run_id: str) -> None:
	"""Test/ops helper: force the lease into the past (as if the runner died)."""
	frappe.db.set_value(
		"Agent Run",
		run_id,
		"lease_expires_at",
		add_to_date(now_datetime(), seconds=-1),
		update_modified=False,
	)
