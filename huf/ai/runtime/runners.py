"""Runner registry, scoped credentials, capability discovery and heartbeat (T01-PR7).

A *Runner* is a machine principal bound to exactly one Runtime Pool. It authenticates with a
pool-scoped *Runner Token* (ADR 0002 (a)); it never acts as a user and no endpoint takes a
user id from the payload.

Token: ``<token_id>.<secret>`` shown once at creation. Only ``sha256(secret)`` (the
*verifier*) is stored. Requests are HMAC-SHA256 signed with the verifier as key (the runner
derives it from its secret), so the secret itself never travels, and carry a timestamp and
nonce; nonces are kept in a Redis replay cache for twice the clock-skew window.

Dark by default: the runner endpoints answer only when site config ``huf_runner_api_enabled``
is truthy. Nothing here changes the existing run path.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time

import frappe
from frappe.utils import add_to_date, cint, now_datetime

SCOPE_RUNNER = "runner"
MAX_SKEW_S = 60
NONCE_TTL_S = 2 * MAX_SKEW_S
HEARTBEAT_DB_INTERVAL_S = 30
DEFAULT_OFFLINE_S = 120
DEFAULT_RATE_LIMIT_PER_MIN = 240
MAX_CAPABILITIES_BYTES = 4096
TIERS = ("Trusted", "Restricted", "Untrusted")
EXECUTOR_KINDS = ("headless",)
BOOL_CAPS = ("gpu", "browser", "docker", "ssh")
HEADER_TOKEN = "X-Huf-Runner-Token"  # noqa: S105
HEADER_TS = "X-Huf-Timestamp"
HEADER_NONCE = "X-Huf-Nonce"
HEADER_SIG = "X-Huf-Signature"
GENERIC_AUTH_ERROR = "Invalid runner credentials"


def enabled() -> bool:
	try:
		return bool(int(frappe.conf.get("huf_runner_api_enabled") or 0))
	except (TypeError, ValueError):
		return False


class AuthContext:
	def __init__(self, runner: str, pool: str, token_id: str):
		self.runner, self.pool, self.token_id = runner, pool, token_id


# --------------------------------------------------------------------------
# Token + signature primitives (frappe-free, unit tested)
# --------------------------------------------------------------------------


def hash_secret(secret: str) -> str:
	return hashlib.sha256(secret.encode()).hexdigest()


WRAP_PREFIX = "p1:"


def _mask(pepper: bytes, token_id: str) -> bytes:
	return hmac.new(pepper, b"huf-runner-verifier\x00" + token_id.encode(), hashlib.sha256).digest()


def wrap_verifier(verifier_hex: str, token_id: str, pepper: bytes) -> str:
	"""Store form of the HMAC key: XOR-masked with a server-side pepper keyed on token_id.

	A database-only leak (or a SQL read of ``token_hash``) no longer yields a usable signing key;
	the site secret is also required.
	"""
	raw = bytes.fromhex(verifier_hex)
	return WRAP_PREFIX + bytes(a ^ b for a, b in zip(raw, _mask(pepper, token_id), strict=True)).hex()


def unwrap_verifier(stored: str, token_id: str, pepper: bytes) -> str:
	"""Inverse of ``wrap_verifier``; legacy un-prefixed values pass through (pre-patch rows)."""
	stored = stored or ""
	if not stored.startswith(WRAP_PREFIX):
		return stored
	raw = bytes.fromhex(stored[len(WRAP_PREFIX):])
	return bytes(a ^ b for a, b in zip(raw, _mask(pepper, token_id), strict=True)).hex()


def _pepper() -> bytes:
	from frappe.utils.password import get_encryption_key

	return str(get_encryption_key()).encode()


def new_token() -> tuple[str, str, str]:
	"""(token_id, secret, verifier). The secret is returned to the caller once and never stored."""
	token_id = "hrt_" + secrets.token_hex(6)
	secret = secrets.token_urlsafe(32)
	return token_id, secret, hash_secret(secret)


def sign_request(verifier: str, method: str, path: str, ts, nonce: str, body: bytes = b"") -> str:
	msg = "\n".join([method.upper(), path, str(ts), nonce, hashlib.sha256(body or b"").hexdigest()])
	return hmac.new(verifier.encode(), msg.encode(), hashlib.sha256).hexdigest()


def client_headers(token: str, method: str, path: str, body: bytes = b"", ts=None, nonce=None) -> dict:
	"""What a runner sends (used by the reference runner and tests)."""
	token_id, _, secret = token.partition(".")
	ts = int(ts if ts is not None else time.time())
	nonce = nonce or secrets.token_hex(12)
	sig = sign_request(hash_secret(secret), method, path, ts, nonce, body)
	return {HEADER_TOKEN: token_id, HEADER_TS: str(ts), HEADER_NONCE: nonce, HEADER_SIG: sig}


class MemoryReplayCache:
	def __init__(self):
		self._seen: dict[str, float] = {}

	def add(self, key: str, ttl: int) -> bool:
		now = time.monotonic()
		self._seen = {k: v for k, v in self._seen.items() if v > now}
		if key in self._seen:
			return False
		self._seen[key] = now + ttl
		return True


class RedisReplayCache:
	def add(self, key: str, ttl: int) -> bool:
		import redis

		client = redis.Redis(connection_pool=frappe.cache().connection_pool)
		return bool(client.set(frappe.cache().make_key(f"huf:runner:nonce:{key}"), 1, nx=True, ex=ttl))


_replay_cache = None


def set_replay_cache(cache) -> None:
	global _replay_cache
	_replay_cache = cache


def _replay():
	return _replay_cache or RedisReplayCache()


# --------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------


def _deny(reason: str):
	frappe.logger("huf").warning(f"runner auth denied: {reason}")
	raise frappe.AuthenticationError(GENERIC_AUTH_ERROR)


def _rate_limit(token_id: str) -> None:
	limit = cint(frappe.conf.get("huf_runner_rate_limit_per_min") or DEFAULT_RATE_LIMIT_PER_MIN)
	if limit <= 0:
		return
	bucket = int(time.time() // 60)
	try:
		import redis

		client = redis.Redis(connection_pool=frappe.cache().connection_pool)
		key = frappe.cache().make_key(f"huf:runner:rl:{token_id}:{bucket}")
		count = client.incr(key)
		if count == 1:
			client.expire(key, 120)
	except Exception:
		return  # advisory limiter; signatures + nonces are the security boundary
	if count > limit:
		frappe.throw("Too many requests", frappe.RateLimitExceededError)


def authenticate(token_id, ts, nonce, signature, method, path, body: bytes = b"", now=None) -> AuthContext:
	"""Verify one signed runner request; raises AuthenticationError with a generic message."""
	if not (token_id and ts and nonce and signature):
		_deny("missing auth headers")
	if len(str(nonce)) < 8 or len(str(nonce)) > 128:
		_deny("bad nonce")
	try:
		ts_i = int(ts)
	except (TypeError, ValueError):
		_deny("bad timestamp")
	if abs((now if now is not None else time.time()) - ts_i) > MAX_SKEW_S:
		_deny("timestamp outside skew")
	row = frappe.db.get_value(
		"Runner Token",
		str(token_id),
		["name", "runner", "pool", "scopes", "expires_on", "revoked", "token_hash", "token_id"],
		as_dict=True,
	)
	if not row:
		_deny("unknown token")
	if row.revoked:
		_deny("token revoked")
	if row.expires_on and row.expires_on < now_datetime():
		_deny("token expired")
	if SCOPE_RUNNER not in (row.scopes or "").split(","):
		_deny("token lacks runner scope")
	expected = sign_request(unwrap_verifier(row.token_hash or "", str(token_id), _pepper()), method, path, ts_i, str(nonce), body)
	if not hmac.compare_digest(expected, str(signature)):
		_deny("bad signature")
	runner = frappe.db.get_value("Runner", row.runner, ["name", "pool", "disabled"], as_dict=True)
	if not runner or runner.disabled:
		_deny("runner missing or disabled")
	if runner.pool != row.pool:
		_deny("token pool does not match runner pool")
	pool_disabled = frappe.db.get_value("Runtime Pool", runner.pool, "disabled")
	if pool_disabled is None or pool_disabled:
		_deny("pool missing or disabled")
	# Replay check last so unauthenticated callers cannot fill the cache.
	try:
		fresh = _replay().add(f"{row.name}:{nonce}", NONCE_TTL_S)
	except Exception:
		_deny("replay cache unavailable")  # fail closed
	if not fresh:
		_deny("nonce replayed")
	_rate_limit(row.name)
	return AuthContext(runner.name, runner.pool, row.name)


# --------------------------------------------------------------------------
# Capabilities
# --------------------------------------------------------------------------


def normalize_capabilities(raw) -> dict:
	"""Validate and canonicalise a capability report; unknown keys are dropped."""
	if raw in (None, "", {}):
		return {}
	if isinstance(raw, str):
		if len(raw.encode()) > MAX_CAPABILITIES_BYTES:
			frappe.throw("capabilities too large", frappe.ValidationError)
		try:
			raw = json.loads(raw)
		except ValueError:
			frappe.throw("capabilities must be a JSON object", frappe.ValidationError)
	if not isinstance(raw, dict):
		frappe.throw("capabilities must be a JSON object", frappe.ValidationError)
	if len(json.dumps(raw).encode()) > MAX_CAPABILITIES_BYTES:
		frappe.throw("capabilities too large", frappe.ValidationError)
	out: dict = {}
	if "max_concurrency" in raw:
		v = raw["max_concurrency"]
		if not isinstance(v, int) or isinstance(v, bool) or v < 0:
			frappe.throw("max_concurrency must be a non-negative integer", frappe.ValidationError)
		out["max_concurrency"] = v
	for key in ("tiers", "providers"):
		if key in raw:
			v = raw[key]
			if not isinstance(v, list) or not all(isinstance(i, str) and 0 < len(i) <= 64 for i in v):
				frappe.throw(f"{key} must be a list of strings", frappe.ValidationError)
			if key == "tiers" and any(i not in TIERS for i in v):
				frappe.throw(f"tiers must be among {', '.join(TIERS)}", frappe.ValidationError)
			out[key] = sorted(set(v))
	if "executor" in raw:
		if raw["executor"] not in EXECUTOR_KINDS:
			frappe.throw(f"executor must be one of {', '.join(EXECUTOR_KINDS)}", frappe.ValidationError)
		out["executor"] = raw["executor"]
	if "ops" in raw:
		from huf.ai.runtime.core.ops import HEADLESS_IMPLEMENTED_OPS

		v = raw["ops"]
		if not isinstance(v, list) or not all(isinstance(i, str) for i in v):
			frappe.throw("ops must be a list of strings", frappe.ValidationError)
		out["ops"] = sorted(set(v) & HEADLESS_IMPLEMENTED_OPS)
	for key in BOOL_CAPS:
		if key in raw:
			if not isinstance(raw[key], bool):
				frappe.throw(f"{key} must be true or false", frappe.ValidationError)
			out[key] = raw[key]
	return out


def dump_capabilities(caps: dict) -> str | None:
	return json.dumps(caps, sort_keys=True) if caps else None


def _load_caps(raw) -> dict:
	if isinstance(raw, dict):
		return raw
	try:
		v = json.loads(raw) if raw else {}
	except ValueError:
		return {}
	return v if isinstance(v, dict) else {}


def capability_warnings(pool: str | None, caps) -> list[str]:
	"""Pool-required capabilities (gpu/browser/docker/ssh) the runner does not offer."""
	caps = _load_caps(caps)
	if not pool or not frappe.db.exists("Runtime Pool", pool):
		return []
	required = frappe.get_all(
		"Runtime Pool Capability", filters={"parent": pool, "parenttype": "Runtime Pool"}, pluck="capability"
	)
	return [f"Pool requires '{c}' but the runner does not report it" for c in required if not caps.get(c)]


# --------------------------------------------------------------------------
# Lifecycle: create / rotate / revoke (admin), register / heartbeat / describe (runner)
# --------------------------------------------------------------------------


def _issue_token(runner: str, pool: str, ttl_days: int | None = None) -> tuple[str, str]:
	token_id, secret, verifier = new_token()
	doc = frappe.get_doc(
		{
			"doctype": "Runner Token",
			"token_id": token_id,
			"runner": runner,
			"pool": pool,
			"scopes": SCOPE_RUNNER,
			"token_hash": wrap_verifier(verifier, token_id, _pepper()),
			"expires_on": add_to_date(now_datetime(), days=ttl_days) if ttl_days else None,
		}
	)
	doc.insert(ignore_permissions=True)
	return token_id, f"{token_id}.{secret}"


def create_runner(runner_name: str, pool: str, kind: str = "Process", ttl_days: int | None = None) -> dict:
	doc = frappe.get_doc(
		{
			"doctype": "Runner",
			"runner_name": runner_name,
			"pool": pool,
			"kind": kind,
			"registered_by": frappe.session.user,
		}
	)
	doc.insert(ignore_permissions=True)
	token_id, token = _issue_token(doc.name, doc.pool, ttl_days)
	return {"runner": doc.name, "pool": doc.pool, "token_id": token_id, "token": token}


def rotate_token(runner: str, overlap_hours: int = 24, ttl_days: int | None = None) -> dict:
	"""Issue a new token; older active tokens expire after the overlap window (0 = revoke now)."""
	pool = frappe.db.get_value("Runner", runner, "pool")
	if not pool:
		frappe.throw("Runner not found", frappe.DoesNotExistError)
	token_id, token = _issue_token(runner, pool, ttl_days)
	now = now_datetime()
	for old in frappe.get_all(
		"Runner Token", filters={"runner": runner, "revoked": 0, "name": ["!=", token_id]}, pluck="name"
	):
		if overlap_hours and overlap_hours > 0:
			frappe.db.set_value(
				"Runner Token", old, {"expires_on": add_to_date(now, hours=overlap_hours), "rotated_on": now}
			)
		else:
			frappe.db.set_value("Runner Token", old, {"revoked": 1, "rotated_on": now})
	return {"runner": runner, "token_id": token_id, "token": token}


def revoke_runner(runner: str) -> int:
	"""Immediate: revoke every token and disable the runner."""
	names = frappe.get_all("Runner Token", filters={"runner": runner, "revoked": 0}, pluck="name")
	for n in names:
		frappe.db.set_value("Runner Token", n, "revoked", 1)
	if frappe.db.exists("Runner", runner):
		frappe.db.set_value("Runner", runner, {"disabled": 1, "status": "Disabled"})
	forget(runner)
	return len(names)


def _redis():
	import redis

	return redis.Redis(connection_pool=frappe.cache().connection_pool)


def _seen_key(runner: str) -> str:
	return frappe.cache().make_key(f"huf:runner:dbwrite:{runner}")


def forget(runner: str) -> None:
	try:
		_redis().delete(_seen_key(runner))
	except Exception:  # noqa: S110, BLE001
		pass


def register(ctx: AuthContext, capabilities=None, version: str | None = None) -> dict:
	caps = normalize_capabilities(capabilities)
	warnings = capability_warnings(ctx.pool, caps)
	frappe.db.set_value(
		"Runner",
		ctx.runner,
		{
			"capabilities": dump_capabilities(caps),
			"capability_warning": "; ".join(warnings) or None,
			"version": (version or "")[:64] or None,
			"status": "Online",
			"last_seen": now_datetime(),
		},
	)
	try:
		_redis().set(_seen_key(ctx.runner), 1, ex=HEARTBEAT_DB_INTERVAL_S)
	except Exception:  # noqa: S110, BLE001
		pass
	return {
		"runner": ctx.runner,
		"pool": ctx.pool,
		"status": "Online",
		"warnings": warnings,
		"heartbeat_interval_s": HEARTBEAT_DB_INTERVAL_S,
	}


def heartbeat(ctx: AuthContext) -> dict:
	"""Liveness; the DB is written at most every HEARTBEAT_DB_INTERVAL_S (Redis gate between)."""
	write = True
	try:
		write = bool(_redis().set(_seen_key(ctx.runner), 1, nx=True, ex=HEARTBEAT_DB_INTERVAL_S))
	except Exception:
		write = True
	if write:
		frappe.db.set_value("Runner", ctx.runner, {"status": "Online", "last_seen": now_datetime()})
	return {"runner": ctx.runner, "status": "Online", "db_written": write}


def describe(ctx: AuthContext) -> dict:
	doc = frappe.db.get_value(
		"Runner",
		ctx.runner,
		["status", "kind", "version", "capabilities", "capability_warning", "last_seen"],
		as_dict=True,
	)
	pool = (
		frappe.db.get_value(
			"Runtime Pool",
			ctx.pool,
			["queue_name", "priority", "max_concurrency", "workspace_affinity"],
			as_dict=True,
		)
		or {}
	)
	required = frappe.get_all(
		"Runtime Pool Capability",
		filters={"parent": ctx.pool, "parenttype": "Runtime Pool"},
		pluck="capability",
	)
	return {
		"runner": ctx.runner,
		"pool": ctx.pool,
		"status": doc.status,
		"kind": doc.kind,
		"version": doc.version,
		"capabilities": _load_caps(doc.capabilities),
		"warnings": capability_warnings(ctx.pool, doc.capabilities),
		"pool_requires": sorted(required),
		"pool_limits": {"max_concurrency": pool.get("max_concurrency") or 0},
		"protocol": 1,
	}


def mark_offline_runners() -> int:
	"""Scheduler (every minute): Online runners silent past the threshold become Offline."""
	try:
		threshold = cint(frappe.conf.get("huf_runner_offline_s") or DEFAULT_OFFLINE_S)
		cutoff = add_to_date(now_datetime(), seconds=-threshold)
		stale = frappe.get_all(
			"Runner", filters={"status": "Online", "disabled": 0, "last_seen": ["<", cutoff]}, pluck="name"
		)
		for name in stale:
			frappe.db.set_value("Runner", name, "status", "Offline")
		return len(stale)
	except Exception as exc:  # never break the scheduler
		frappe.logger("huf").warning(f"mark_offline_runners failed: {exc!s}")
		return 0


def list_runners() -> list[dict]:
	return frappe.get_all(
		"Runner",
		fields=["name", "kind", "pool", "status", "last_seen", "version", "capability_warning", "disabled"],
		order_by="modified desc",
		limit_page_length=500,
	)
