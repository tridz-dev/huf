"""Versioned execution manifest v1 (T01-PR6, ADR 0002).

A pure-data, Frappe-free description of everything the model loop needs for one
attempt of an ``Agent Run``. This module must never import ``frappe``.

Version negotiation rule:
	* ``manifest_version`` is ``"<major>.<minor>"``. A reader accepts any minor of a
	  major it knows (``SUPPORTED_MAJOR``) and rejects every other major.
	* Unknown fields (added by a later minor) are ignored on read, never an error.
	* Removing or retyping a field requires a new major.

Security:
	* A manifest never carries secrets; credentials are ``credential_ref`` only.
	  ``assert_no_secrets`` scans keys and values and the builder calls it.
	* ``sign``/``verify`` bind the HMAC to run_id + attempt + runner_id + nonce +
	  expiry, with ``kid`` key generations and a replay cache.
	* Canonical JSON is capped at ``MAX_MANIFEST_BYTES`` (1 MB).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Protocol

SUPPORTED_MAJOR = 1
MANIFEST_VERSION = "1.0"
SCHEMA_VERSION = 1
MAX_MANIFEST_BYTES = 1024 * 1024
SIGNATURE_ALG = "HS256"
DEFAULT_TTL_S = 3600

EFFECT_CLASSES = ("read", "write", "external", "unknown")
APPROVAL_MODES = ("none", "ask", "always")
CREDENTIAL_KINDS = ("huf_secret", "none")


class ManifestError(ValueError):
	"""Raised when a manifest is invalid, unsupported or fails verification."""


# --------------------------------------------------------------------------- dataclasses


@dataclass
class AgentSpec:
	name: str
	instructions_hash: str = ""
	instructions_ref: str = ""
	config: dict = field(default_factory=dict)


@dataclass
class ModelSpec:
	provider: str
	model: str
	params: dict = field(default_factory=dict)


@dataclass
class CredentialRef:
	kind: str = "huf_secret"
	id: str = ""


@dataclass
class ToolSpec:
	name: str
	json_schema: dict = field(default_factory=dict)
	description: str = ""
	effect_class: str = "unknown"
	requires_approval: bool = False
	tier: str = ""


@dataclass
class Policies:
	approval_mode: str = "none"
	network_policy_id: str = ""
	allowed_domains: list = field(default_factory=list)
	data_scope: dict = field(default_factory=dict)


@dataclass
class ContextSpec:
	limits: dict = field(default_factory=dict)
	history_ref: str = ""
	inline_messages: list = field(default_factory=list)
	memory_refs: list = field(default_factory=list)
	knowledge_refs: list = field(default_factory=list)


@dataclass
class Budget:
	max_tokens: int | None = None
	max_cost: float | None = None
	deadline_at: str | None = None


@dataclass
class WorkspaceRef:
	workspace_id: str = ""
	binding: str = ""
	mode: str = "rw"


@dataclass
class Callback:
	api_base: str = ""
	run_token_ref: str = ""


@dataclass
class TraceSpec:
	trace_id: str = ""
	parent_span: str = ""


@dataclass
class ExecutionManifest:
	run_id: str
	agent: AgentSpec
	model: ModelSpec
	attempt: int = 1
	manifest_version: str = MANIFEST_VERSION
	credential_ref: CredentialRef = field(default_factory=CredentialRef)
	tools: list = field(default_factory=list)
	policies: Policies = field(default_factory=Policies)
	context: ContextSpec = field(default_factory=ContextSpec)
	budget: Budget = field(default_factory=Budget)
	workspace_ref: WorkspaceRef | None = None
	callback: Callback = field(default_factory=Callback)
	trace: TraceSpec = field(default_factory=TraceSpec)
	# Carried for in-worker runs only; a remote runner must ignore these.
	local_only: dict = field(default_factory=dict)

	def to_dict(self) -> dict:
		return asdict(self)

	@classmethod
	def from_dict(cls, data: dict) -> ExecutionManifest:
		validate(data)
		return cls(
			run_id=data["run_id"],
			attempt=int(data.get("attempt", 1)),
			manifest_version=data["manifest_version"],
			agent=_build(AgentSpec, data["agent"]),
			model=_build(ModelSpec, data["model"]),
			credential_ref=_build(CredentialRef, data.get("credential_ref") or {}),
			tools=[_build(ToolSpec, t) for t in data.get("tools") or []],
			policies=_build(Policies, data.get("policies") or {}),
			context=_build(ContextSpec, data.get("context") or {}),
			budget=_build(Budget, data.get("budget") or {}),
			workspace_ref=_build(WorkspaceRef, data["workspace_ref"]) if data.get("workspace_ref") else None,
			callback=_build(Callback, data.get("callback") or {}),
			trace=_build(TraceSpec, data.get("trace") or {}),
			local_only=dict(data.get("local_only") or {}),
		)


def _build(cls, data: dict):
	"""Instantiate ``cls`` from ``data`` ignoring unknown (future-minor) keys."""
	known = {f.name for f in fields(cls)}
	return cls(**{k: v for k, v in (data or {}).items() if k in known})


# --------------------------------------------------------------------------- validation

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)$")
_TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,128}$")


def parse_version(version: Any) -> tuple[int, int]:
	m = _VERSION_RE.match(str(version or ""))
	_req(m is not None, f"invalid manifest_version {version!r}")
	return int(m.group(1)), int(m.group(2))


def _req(cond: bool, msg: str) -> None:
	if not cond:
		raise ManifestError(msg)


def validate(data: Any) -> None:
	"""Validate a manifest dict. Mirrors ``manifest.schema.json`` (kept in sync by tests)."""
	_req(isinstance(data, dict), "manifest must be an object")
	major, _minor = parse_version(data.get("manifest_version"))
	_req(major == SUPPORTED_MAJOR, f"unsupported manifest major version {major}")
	_req(isinstance(data.get("run_id"), str) and data["run_id"], "run_id required")
	attempt = data.get("attempt", 1)
	_req(isinstance(attempt, int) and not isinstance(attempt, bool) and attempt >= 1, "attempt must be >= 1")
	agent = data.get("agent")
	_req(
		isinstance(agent, dict) and isinstance(agent.get("name"), str) and agent["name"],
		"agent.name required",
	)
	model = data.get("model")
	_req(isinstance(model, dict), "model required")
	for key in ("provider", "model"):
		_req(isinstance(model.get(key), str) and model[key], f"model.{key} required")
	cred = data.get("credential_ref") or {}
	_req(isinstance(cred, dict), "credential_ref must be an object")
	_req(cred.get("kind", "huf_secret") in CREDENTIAL_KINDS, "credential_ref.kind invalid")
	tools = data.get("tools") or []
	_req(isinstance(tools, list), "tools must be a list")
	seen = set()
	for tool in tools:
		_req(isinstance(tool, dict), "tool must be an object")
		name = tool.get("name")
		_req(isinstance(name, str) and _TOOL_NAME_RE.match(name or ""), f"invalid tool name {name!r}")
		_req(name not in seen, f"duplicate tool {name}")
		seen.add(name)
		_req(isinstance(tool.get("json_schema", {}), dict), f"tool {name} json_schema must be an object")
		_req(tool.get("effect_class", "unknown") in EFFECT_CLASSES, f"tool {name} effect_class invalid")
	policies = data.get("policies") or {}
	_req(isinstance(policies, dict), "policies must be an object")
	_req(policies.get("approval_mode", "none") in APPROVAL_MODES, "policies.approval_mode invalid")
	_req(isinstance(policies.get("allowed_domains", []), list), "policies.allowed_domains must be a list")
	for key in ("context", "budget", "callback", "trace", "local_only"):
		_req(isinstance(data.get(key) or {}, dict), f"{key} must be an object")
	ws = data.get("workspace_ref")
	_req(ws is None or isinstance(ws, dict), "workspace_ref must be an object or null")
	_req(len(canonical_json(data)) <= MAX_MANIFEST_BYTES, "manifest exceeds 1 MB")


# --------------------------------------------------------------------------- secrets guard

_SECRET_KEY_RE = re.compile(
	r"(^|_)(api_?key|secret|password|passwd|token|access_token|private_key|authorization)$", re.I
)
_SECRET_VALUE_RE = re.compile(
	r"(sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}"
	r"|gh[pousr]_[A-Za-z0-9]{30,}|xox[abpr]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
	r"|Bearer\s+[A-Za-z0-9._~+/-]{16,})"
)
# Keys whose values are references, never key material.
_REF_KEYS = {"run_token_ref", "credential_ref", "history_ref", "instructions_ref"}


def find_secrets(obj: Any, path: str = "") -> list[str]:
	"""Return JSON paths that look like secret material."""
	hits: list[str] = []
	if isinstance(obj, dict):
		for k, v in obj.items():
			p = f"{path}.{k}" if path else str(k)
			if k in _REF_KEYS:
				# Refs are pointers: skip the key-name test but still scan string values.
				if isinstance(v, str) and _SECRET_VALUE_RE.search(v):
					hits.append(p)
				elif isinstance(v, (dict, list)):
					hits.extend(find_secrets(v, p))
				continue
			# json_schema property names describe parameters, not values.
			if k == "json_schema":
				continue
			if _SECRET_KEY_RE.search(str(k)) and v not in (None, "", {}, [], False, 0):
				hits.append(p)
				continue
			hits.extend(find_secrets(v, p))
	elif isinstance(obj, list):
		for i, v in enumerate(obj):
			hits.extend(find_secrets(v, f"{path}[{i}]"))
	elif isinstance(obj, str) and _SECRET_VALUE_RE.search(obj):
		hits.append(path)
	return hits


def assert_no_secrets(data: dict) -> None:
	hits = find_secrets(data)
	_req(not hits, f"manifest contains secret-like values at: {', '.join(hits)}")


# --------------------------------------------------------------------------- tool schema sanitising


def sanitize_tool_name(name: str) -> str:
	"""Same rule as ``sdk_tools.create_function_tool``."""
	return re.sub(r"[^a-zA-Z0-9_-]", "_", name or "")[:128]


def sanitize_tool_schema(parameters: Any) -> dict:
	"""Same normalisation as ``sdk_tools.create_function_tool`` (typeless -> empty object)."""
	if not isinstance(parameters, dict) or not parameters.get("type"):
		parameters = {
			"type": "object",
			"properties": {},
			**(parameters if isinstance(parameters, dict) else {}),
		}
		parameters["type"] = "object"
	return json.loads(json.dumps(parameters, default=str))


# --------------------------------------------------------------------------- canonical JSON + hashing


def canonical_json(data: Any) -> bytes:
	return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()


def sha256_hex(text: str | bytes) -> str:
	if isinstance(text, str):
		text = text.encode()
	return hashlib.sha256(text).hexdigest()


# --------------------------------------------------------------------------- keys


def derive_key(master_secret: str | bytes, generation: int, info: bytes = b"huf-manifest-v1") -> bytes:
	"""HKDF-SHA256 (RFC 5869) of the site secret for key generation ``generation``."""
	if isinstance(master_secret, str):
		master_secret = master_secret.encode()
	_req(bool(master_secret), "master secret required")
	salt = f"kid:{int(generation)}".encode()
	prk = hmac.new(salt, master_secret, hashlib.sha256).digest()
	return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


class ReplayCache(Protocol):
	def add_if_absent(self, key: str, ttl_s: int) -> bool:
		"""Return True if ``key`` was newly stored, False if seen before."""


class InMemoryReplayCache:
	def __init__(self, clock=time.time):
		self._seen: dict[str, float] = {}
		self._clock = clock

	def add_if_absent(self, key: str, ttl_s: int) -> bool:
		now = self._clock()
		self._seen = {k: exp for k, exp in self._seen.items() if exp > now}
		if key in self._seen:
			return False
		self._seen[key] = now + max(int(ttl_s), 1)
		return True


# --------------------------------------------------------------------------- sign / verify


def _b64(raw: bytes) -> str:
	return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _signing_input(header: dict, manifest: dict) -> bytes:
	return canonical_json({"header": header, "manifest": manifest})


def sign(
	manifest: dict | ExecutionManifest,
	key: bytes,
	kid: int,
	runner_id: str,
	*,
	ttl_s: int = DEFAULT_TTL_S,
	now: float | None = None,
	nonce: str | None = None,
) -> dict:
	"""Return a signed envelope ``{header, manifest, sig}``."""
	data = manifest.to_dict() if isinstance(manifest, ExecutionManifest) else manifest
	validate(data)
	assert_no_secrets(data)
	_req(bool(runner_id), "runner_id required")
	issued = int(now if now is not None else time.time())
	header = {
		"alg": SIGNATURE_ALG,
		"kid": int(kid),
		"run_id": data["run_id"],
		"attempt": int(data.get("attempt", 1)),
		"runner_id": runner_id,
		"nonce": nonce or secrets.token_urlsafe(16),
		"issued_at": issued,
		"expires_at": issued + int(ttl_s),
		"manifest_version": data["manifest_version"],
	}
	sig = hmac.new(key, _signing_input(header, data), hashlib.sha256).digest()
	return {"header": header, "manifest": data, "sig": _b64(sig)}


def verify(
	envelope: dict,
	keys: dict[int, bytes],
	runner_id: str,
	*,
	replay_cache: ReplayCache | None = None,
	now: float | None = None,
) -> ExecutionManifest:
	"""Verify an envelope and return the parsed manifest, or raise ``ManifestError``.

	``keys`` maps accepted ``kid`` -> key (current and overlap-window previous).
	"""
	_req(isinstance(envelope, dict), "envelope must be an object")
	header, data, sig = envelope.get("header"), envelope.get("manifest"), envelope.get("sig")
	_req(isinstance(header, dict) and isinstance(data, dict) and isinstance(sig, str), "malformed envelope")
	_req(header.get("alg") == SIGNATURE_ALG, "unsupported signature alg")
	kid = header.get("kid")
	_req(isinstance(kid, int) and not isinstance(kid, bool), "invalid kid")
	key = keys.get(kid)
	_req(key is not None, "unknown kid")
	expected = _b64(hmac.new(key, _signing_input(header, data), hashlib.sha256).digest())
	_req(hmac.compare_digest(expected, sig), "bad signature")
	_req(header.get("run_id") == data.get("run_id"), "run_id mismatch")
	_req(header.get("attempt") == data.get("attempt", 1), "attempt mismatch")
	_req(header.get("runner_id") == runner_id, "wrong runner")
	ts = now if now is not None else time.time()
	expires_at = header.get("expires_at")
	_req(isinstance(expires_at, int) and not isinstance(expires_at, bool), "invalid expires_at")
	_req(ts < expires_at, "signature expired")
	_req(isinstance(header.get("nonce"), str) and header["nonce"], "nonce required")
	manifest = ExecutionManifest.from_dict(data)
	if replay_cache is not None:
		replay_key = f"{header['run_id']}:{header['attempt']}:{header['nonce']}"
		ttl = max(int(header["expires_at"] - ts), 1)
		_req(replay_cache.add_if_absent(replay_key, ttl), "replayed manifest")
	return manifest
