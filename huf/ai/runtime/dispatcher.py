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

import base64
import hashlib
import hmac
import json
import re
import time

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from huf.ai.runtime import leases, runners

PROTOCOL = 1
PROTOCOL_HEADER = "X-Huf-Runner-Protocol"
DEFAULT_LEASE_TTL_S = 60
MAX_CLAIM_WAIT_S = 10
MAX_CLAIM_BATCH = 5
MAX_EVENTS_PER_BATCH = 100
MAX_EVENT_BYTES = 64 * 1024
MAX_BATCH_BYTES = 256 * 1024
MAX_RESULT_BYTES = 1024 * 1024
MAX_REF_LEN = 1024
STATE_TTL_S = 24 * 3600
EVENT_TYPE_RE = re.compile(r"^[a-z][a-z0-9_.]{0,47}$")
SERVER_CONTEXT_KEYS = ("conversation_id", "agent_run_id", "agent_name", "user", "ignore_permissions")


class LeaseFenced(frappe.ValidationError):
	"""The lease token is invalid, for another run/attempt/runner, expired or fenced."""

	http_status_code = 409


class ProtocolError(frappe.ValidationError):
	http_status_code = 422


# --------------------------------------------------------------------------
# Flags + routing
# --------------------------------------------------------------------------


def enabled() -> bool:
	return runners.enabled()


def runner_pools() -> set[str]:
	raw = frappe.conf.get("huf_runner_pools") or []
	if isinstance(raw, str):
		raw = [p.strip() for p in raw.split(",")]
	return {str(p) for p in raw if p}


def is_runner_pool(pool_name: str | None) -> bool:
	return bool(pool_name) and pool_name in runner_pools()


def runner_online(pool_name: str) -> bool:
	return bool(frappe.db.exists("Runner", {"pool": pool_name, "status": "Online", "disabled": 0}))


def _fallback_to_worker() -> bool:
	try:
		return bool(int(frappe.conf.get("huf_runner_fallback_to_worker", 1)))
	except (TypeError, ValueError):
		return True


def defer_to_runner(agent: str | None) -> bool:
	"""True when the RQ drainer must leave this agent's Queued run for a runner. Never raises."""
	if not enabled() or not agent:
		return False
	try:
		from huf.ai.runtime.pools import resolve_pool

		pool = resolve_pool(agent)
		if not pool or not is_runner_pool(pool.name):
			return False
		return runner_online(pool.name) or not _fallback_to_worker()
	except Exception as exc:  # routing must never break the worker path
		frappe.logger("huf").warning(f"runner routing failed for agent {agent!r}: {exc!s}")
		return False


def lease_ttl() -> int:
	try:
		return max(10, int(frappe.conf.get("huf_runner_lease_ttl_s") or DEFAULT_LEASE_TTL_S))
	except (TypeError, ValueError):
		return DEFAULT_LEASE_TTL_S


def owner_for(runner: str) -> str:
	return f"runner:{runner}"


# --------------------------------------------------------------------------
# Lease token (pure helpers, unit tested)
# --------------------------------------------------------------------------


def _b64(raw: bytes) -> str:
	return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
	return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def lease_key() -> bytes:
	from frappe.utils.password import get_encryption_key

	from huf.ai.runtime.core.manifest import derive_key

	return derive_key(get_encryption_key(), 1, info=b"huf-runner-lease-v1")


def mint_lease_token(key: bytes, run_id: str, attempt: int, runner: str, expires_at: int) -> str:
	payload = json.dumps(
		{"run": run_id, "attempt": int(attempt), "runner": runner, "exp": int(expires_at)},
		sort_keys=True,
		separators=(",", ":"),
	).encode()
	return f"{_b64(payload)}.{_b64(hmac.new(key, payload, hashlib.sha256).digest())}"


def read_lease_token(key: bytes, token: str, run_id: str, runner: str, now: float | None = None) -> dict:
	"""Verify signature and binding (run + runner + expiry); returns the payload."""
	try:
		p64, s64 = str(token or "").split(".", 1)
		payload = _unb64(p64)
		sig = _unb64(s64)
	except (ValueError, TypeError):
		raise LeaseFenced("invalid lease token") from None
	if not hmac.compare_digest(hmac.new(key, payload, hashlib.sha256).digest(), sig):
		raise LeaseFenced("invalid lease token")
	data = json.loads(payload)
	if data.get("run") != run_id or data.get("runner") != runner:
		raise LeaseFenced("lease token is not for this run")
	if (now if now is not None else time.time()) >= int(data.get("exp") or 0):
		raise LeaseFenced("lease token expired")
	return data


def _token_exp(lease_expires_at) -> int:
	# Site-timezone naive datetime -> epoch, independent of the host timezone.
	return int(time.time() + (get_datetime(lease_expires_at) - now_datetime()).total_seconds())


def check_lease(ctx: runners.AuthContext, run_id: str, token: str) -> dict:
	"""Token + live row check (the fence). Returns the run row."""
	data = read_lease_token(lease_key(), token, run_id, ctx.runner)
	row = frappe.db.get_value(
		"Agent Run",
		run_id,
		[
			"name",
			"status",
			"attempt",
			"lease_owner",
			"lease_expires_at",
			"agent",
			"conversation",
			"owner",
			"runtime_pool",
			"model",
		],
		as_dict=True,
	)
	if not row or row.runtime_pool != ctx.pool:
		raise LeaseFenced("lease token is not for this run")
	if int(row.attempt or 0) != int(data["attempt"]):
		raise LeaseFenced("stale attempt")
	if row.status != "Started" or row.lease_owner != owner_for(ctx.runner):
		raise LeaseFenced("lease lost")
	if not leases.lease_live(row):
		raise LeaseFenced("lease expired")
	return row


# --------------------------------------------------------------------------
# Redis state (event seq, idempotency, checkpoints, approvals, tool results)
# --------------------------------------------------------------------------


def _r():
	import redis

	return redis.Redis(connection_pool=frappe.cache().connection_pool)


def _k(*parts) -> str:
	return frappe.cache().make_key("huf:runner:" + ":".join(str(p) for p in parts))


def _get_json(key: str):
	raw = _r().get(key)
	return json.loads(raw) if raw else None


def _set_json(key: str, value, nx: bool = False) -> bool:
	return bool(_r().set(key, json.dumps(value, default=str), ex=STATE_TTL_S, nx=nx))


def _audit(action: str, ctx: runners.AuthContext, run_id: str | None, **extra) -> None:
	frappe.logger("huf.runner").info(
		json.dumps(
			{"action": action, "runner": ctx.runner, "pool": ctx.pool, "run": run_id, **extra}, default=str
		)
	)


# --------------------------------------------------------------------------
# Claim
# --------------------------------------------------------------------------


def _candidates(pool_name: str, limit: int = 50) -> list[dict]:
	"""Oldest Queued runs of the pool's agents; one per conversation, none behind a live run."""
	from huf.ai.runtime.pools import resolve_pool

	rows = frappe.get_all(
		"Agent Run",
		filters={"status": "Queued"},
		fields=["name", "agent", "conversation", "owner"],
		order_by="creation asc",
		limit_page_length=limit,
	)
	agent_pool: dict = {}
	seen_conv: set = set()
	out = []
	for r in rows:
		if r.agent not in agent_pool:
			p = resolve_pool(r.agent)
			agent_pool[r.agent] = p.name if p else None
		if agent_pool[r.agent] != pool_name or r.conversation in seen_conv:
			continue
		seen_conv.add(r.conversation)
		if r.conversation and frappe.db.exists(
			"Agent Run", {"conversation": r.conversation, "status": "Started"}
		):
			continue
		out.append(r)
	return out


def _try_claim(ctx: runners.AuthContext, row) -> dict | None:
	from huf.ai.agent.integration import _guarded_fail_queued_run, _guarded_start_queued_run
	from huf.ai.run_control import CANCELLED_BY_USER, is_run_cancelled
	from huf.ai.runtime import admission
	from huf.ai.runtime.pools import admit_run, quota_error

	if is_run_cancelled(row.name):
		_guarded_fail_queued_run(row.name, CANCELLED_BY_USER)
		return None
	outcome, pool = admit_run(row.name, row.agent, row.owner)
	if outcome == admission.WAIT:
		return None
	if outcome == admission.QUOTA:
		_guarded_fail_queued_run(row.name, quota_error(pool))
		return None
	owner = owner_for(ctx.runner)
	ttl = lease_ttl()
	attempt = leases.begin_attempt(row.name, pool, owner=owner, ttl=ttl)
	if not attempt or not _guarded_start_queued_run(row.name):
		if pool:
			admission.release(pool.name, row.name, row.owner or "Guest")
		leases.release(row.name, owner)
		return None
	frappe.db.set_value("Agent Run", row.name, "start_time", now_datetime(), update_modified=False)
	frappe.db.commit()
	exp = frappe.db.get_value("Agent Run", row.name, "lease_expires_at")
	return _job(ctx, row.name, attempt, exp)


def _job(ctx, run_id: str, attempt: int, lease_expires_at) -> dict:
	from huf.ai.runtime.core.manifest import sign
	from huf.ai.runtime.manifest_builder import build_manifest, signing_keys

	lease_key()  # ensures the site encryption_key exists before deriving manifest keys
	keys = signing_keys()
	kid = max(keys)
	manifest = build_manifest(run_id, attempt)
	envelope = sign(manifest, keys[kid], kid, ctx.runner, ttl_s=lease_ttl() * 10)
	exp = _token_exp(lease_expires_at)
	ckpt = _get_json(_k("ckpt", run_id))
	_reset_seq(run_id, attempt)
	_audit("claim", ctx, run_id, attempt=attempt)
	return {
		"run_id": run_id,
		"attempt": attempt,
		"lease_token": mint_lease_token(lease_key(), run_id, attempt, ctx.runner, exp),
		"lease_expires_at": exp,
		"manifest": envelope,
		"checkpoint": ckpt,
		"protocol": PROTOCOL,
	}


def claim_job(ctx: runners.AuthContext, max_jobs=1, wait_s=0) -> dict:
	"""Claim up to ``max_jobs`` Queued runs of the runner's pool; long-polls up to 10 s."""
	if not is_runner_pool(ctx.pool):
		return {"jobs": [], "reason": "pool is not runner-target", "protocol": PROTOCOL}
	max_jobs = min(max(int(max_jobs or 1), 1), MAX_CLAIM_BATCH)
	deadline = time.monotonic() + min(max(float(wait_s or 0), 0.0), MAX_CLAIM_WAIT_S)
	jobs: list = []
	while True:
		for row in _candidates(ctx.pool):
			job = _try_claim(ctx, row)
			if job:
				jobs.append(job)
				if len(jobs) >= max_jobs:
					break
		if jobs or time.monotonic() >= deadline:
			break
		frappe.db.rollback()  # fresh snapshot for the next poll
		time.sleep(1)
	return {"jobs": jobs, "protocol": PROTOCOL}


# --------------------------------------------------------------------------
# Lease renew / state (cancel poll)
# --------------------------------------------------------------------------


def _cancel_requested(run_id: str) -> bool:
	from huf.ai.run_control import is_run_cancelled

	return is_run_cancelled(run_id)


def renew_lease(ctx: runners.AuthContext, run_id: str, lease_token: str) -> dict:
	row = check_lease(ctx, run_id, lease_token)
	if not leases.renew(run_id, owner_for(ctx.runner), ttl=lease_ttl()):
		raise LeaseFenced("lease lost")
	exp = _token_exp(frappe.db.get_value("Agent Run", run_id, "lease_expires_at"))
	return {
		"lease_token": mint_lease_token(lease_key(), run_id, int(row.attempt), ctx.runner, exp),
		"lease_expires_at": exp,
		"cancel_requested": _cancel_requested(run_id),
	}


def lease_state(ctx: runners.AuthContext, run_id: str, lease_token: str) -> dict:
	"""Cancel poll: the runner stops and completes as Failed when ``cancel_requested``."""
	row = check_lease(ctx, run_id, lease_token)
	return {
		"status": row.status,
		"attempt": int(row.attempt),
		"lease_expires_at": _token_exp(row.lease_expires_at),
		"cancel_requested": _cancel_requested(run_id),
	}


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------


def _seq_key(run_id, attempt):
	return _k("seq", run_id, attempt)


def _reset_seq(run_id, attempt):
	try:
		_r().set(_seq_key(run_id, attempt), 0, ex=STATE_TTL_S)
	except Exception:  # noqa: S110
		pass


def _parse(value, what):
	if isinstance(value, str):
		if len(value.encode()) > MAX_RESULT_BYTES:
			raise ProtocolError(f"{what} too large")
		try:
			return json.loads(value)
		except ValueError:
			raise ProtocolError(f"{what} must be JSON") from None
	return value


def validate_events(events) -> list[dict]:
	events = _parse(events, "events")
	if not isinstance(events, list) or not events:
		raise ProtocolError("events must be a non-empty list")
	if len(events) > MAX_EVENTS_PER_BATCH:
		raise ProtocolError("too many events in batch")
	total = 0
	prev = None
	for ev in events:
		if not isinstance(ev, dict):
			raise ProtocolError("event must be an object")
		seq = ev.get("seq")
		if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
			raise ProtocolError("event seq must be a positive integer")
		if prev is not None and seq != prev + 1:
			raise ProtocolError("event seq must be contiguous")
		prev = seq
		if not EVENT_TYPE_RE.match(str(ev.get("type") or "")):
			raise ProtocolError("invalid event type")
		size = len(json.dumps(ev, default=str).encode())
		if size > MAX_EVENT_BYTES:
			raise ProtocolError("event too large")
		total += size
	if total > MAX_BATCH_BYTES:
		raise ProtocolError("event batch too large")
	return events


def post_events(
	ctx: runners.AuthContext, run_id: str, lease_token: str, events, idempotency_key: str
) -> dict:
	row = check_lease(ctx, run_id, lease_token)
	events = validate_events(events)
	if not idempotency_key or len(str(idempotency_key)) > 128:
		raise ProtocolError("idempotency_key required")
	attempt = int(row.attempt)
	done_key = _k("evt", run_id, attempt, hashlib.sha256(str(idempotency_key).encode()).hexdigest()[:32])
	prior = _get_json(done_key)
	if prior is not None:
		return {**prior, "duplicate": True}
	expected = int(_r().get(_seq_key(run_id, attempt)) or 0) + 1
	if events[0]["seq"] != expected:
		raise ProtocolError(f"out of order: expected seq {expected}")
	user = frappe.db.get_value("Agent Conversation", row.conversation, "owner") if row.conversation else None
	for ev in events:
		frappe.publish_realtime(
			event=f"conversation:{row.conversation}",
			message={
				"type": "runner_event",
				"agent_run_id": run_id,
				"conversation_id": row.conversation,
				"attempt": attempt,
				"seq": ev["seq"],
				"event": ev["type"],
				"data": ev.get("data"),
			},
			user=user or row.owner,
		)
	last = events[-1]["seq"]
	_r().set(_seq_key(run_id, attempt), last, ex=STATE_TTL_S)
	out = {"accepted": len(events), "next_seq": last + 1}
	_set_json(done_key, out)
	return {**out, "duplicate": False}


# --------------------------------------------------------------------------
# Checkpoint
# --------------------------------------------------------------------------


def checkpoint(ctx: runners.AuthContext, run_id: str, lease_token: str, state_blob_ref: str) -> dict:
	"""Store an opaque state reference; handed back on the next attempt's claim."""
	row = check_lease(ctx, run_id, lease_token)
	ref = str(state_blob_ref or "")
	if not ref or len(ref) > MAX_REF_LEN:
		raise ProtocolError("state_blob_ref must be 1..1024 chars")
	value = {"attempt": int(row.attempt), "state_blob_ref": ref, "at": int(time.time())}
	_set_json(_k("ckpt", run_id), value)
	_audit("checkpoint", ctx, run_id, attempt=int(row.attempt))
	return {"stored": True, **value}


# --------------------------------------------------------------------------
# Privileged-op broker: tool calls
# --------------------------------------------------------------------------


def _agent_tool(agent: str, tool_name: str) -> dict | None:
	"""The agent's own tool row by ``tool_name`` (re-read every call), or None."""
	tool_ids = frappe.get_all("Agent Tool", filters={"parent": agent, "parenttype": "Agent"}, pluck="tool")
	if not tool_ids:
		return None
	rows = frappe.get_all(
		"Agent Tool Function",
		filters={"name": ["in", tool_ids], "tool_name": tool_name},
		fields=["name", "tool_name", "requires_confirmation", "types"],
		limit_page_length=1,
	)
	return rows[0] if rows else None


def _call_id_ok(call_id) -> bool:
	return isinstance(call_id, str) and 0 < len(call_id) <= 128


def request_tool(ctx: runners.AuthContext, run_id: str, lease_token: str, call) -> dict:
	"""Execute one tool call for the run through ``invoke_tool`` as the run's owner.

	Identity (user, agent, run, conversation) is derived server-side; payload values for
	them are dropped. Idempotent per ``call_id``. Tools that require confirmation return
	``approval_required`` until a human decides (``decide_tool_call``); the runner re-polls.
	"""
	row = check_lease(ctx, run_id, lease_token)
	call = _parse(call, "call")
	if not isinstance(call, dict):
		raise ProtocolError("call must be an object")
	tool_name, call_id, args = call.get("tool_name"), call.get("call_id"), call.get("args") or {}
	if not isinstance(tool_name, str) or not _call_id_ok(call_id) or not isinstance(args, dict):
		raise ProtocolError("call needs tool_name, call_id and object args")
	if len(json.dumps(args, default=str).encode()) > MAX_RESULT_BYTES:
		raise ProtocolError("args too large")
	result_key = _k("tool", run_id, call_id)
	prior = _get_json(result_key)
	if prior is not None:
		return {**prior, "replayed": True}
	tool = _agent_tool(row.agent, tool_name)
	if not tool:
		_audit("tool_denied", ctx, run_id, tool=tool_name, call_id=call_id)
		return {"status": "denied", "error": f"Tool '{tool_name}' is not enabled for this agent"}
	if tool.requires_confirmation:
		decision = _get_json(_k("approval", run_id, call_id))
		if decision is None:
			_set_json(
				_k("approval", run_id, call_id),
				{"state": "pending", "tool": tool_name, "args": args},
				nx=True,
			)
			_audit("tool_approval_required", ctx, run_id, tool=tool_name, call_id=call_id)
			return {"status": "approval_required", "call_id": call_id}
		if decision.get("state") == "pending":
			return {"status": "approval_required", "call_id": call_id}
		if decision.get("state") != "approved":
			out = {"status": "denied", "error": "Tool call was rejected by a reviewer"}
			_set_json(result_key, out)
			return out
		args = decision.get("args") or args  # execute exactly what the reviewer saw
	clean = {k: v for k, v in args.items() if k not in SERVER_CONTEXT_KEYS}
	out = _invoke_as_run_owner(row, tool_name, call_id, clean)
	_set_json(result_key, out)
	_audit("tool", ctx, run_id, tool=tool_name, call_id=call_id, status=out["status"])
	return out


def _invoke_as_run_owner(row, tool_name: str, call_id: str, args: dict) -> dict:
	from huf.ai.tools.invocation import RunContext, invoke_tool_sync

	user = row.owner or "Guest"
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		ctx = RunContext(
			conversation_id=row.conversation,
			agent_run_id=row.name,
			agent_name=row.agent,
			call_id=call_id,
			user=user,
		)
		res = invoke_tool_sync(tool_name, args, ctx=ctx, telemetry=True)
	finally:
		frappe.set_user(previous)
	if res.denied:
		return {"status": "denied", "error": res.error}
	if not res.success:
		return {"status": "error", "error": res.error}
	return {"status": "ok", "result": json.loads(json.dumps(res.result, default=str))}


def _assert_can_decide(run_id: str) -> None:
	user = frappe.session.user
	if user == "Guest":
		raise frappe.PermissionError("Not permitted")
	if user == "Administrator" or "System Manager" in frappe.get_roles(user):
		return
	if frappe.db.get_value("Agent Run", run_id, "owner") != user:
		raise frappe.PermissionError("Not permitted")


def decide_tool_call(run_id: str, call_id: str, approve: bool) -> dict:
	"""Human decision on a pending runner tool call (run owner or System Manager)."""
	_assert_can_decide(run_id)
	key = _k("approval", run_id, call_id)
	cur = _get_json(key)
	if not cur or cur.get("state") != "pending":
		frappe.throw("No pending tool call", frappe.DoesNotExistError)
	cur.update({"state": "approved" if approve else "rejected", "by": frappe.session.user})
	_set_json(key, cur)
	return {"run_id": run_id, "call_id": call_id, "state": cur["state"]}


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
			"path instead, or have an administrator enable 'Allow Raw Provider Key Lease' on the pool."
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
