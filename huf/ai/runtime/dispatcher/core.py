"""Runner protocol core: constants, routing flags, lease tokens, Redis state."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time

import frappe
from frappe.utils import get_datetime, now_datetime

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
