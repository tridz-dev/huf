"""In-memory approve-once grants for Try-panel draft tests.

A draft test keeps no records, so a parked call cannot be resumed through ``Agent Tool Confirmation``.
Instead the user approves the parked call in the Try panel and the same prompt is re-run with a grant
``(tool, grant_key)``. The grant lives only on ``frappe.local`` for that one request, is bound to the
draft run id, and is consumed by the first matching call, so it can run at most once and never persists.

Each grant also needs a server-issued one-time nonce, handed out inside the parked card and kept in the
cache (bound to the user, agent and grant key, short TTL). ``consume`` deletes it atomically, so replaying
the same ``{tool, grant_key}`` in a later request is refused.
"""

from __future__ import annotations

import frappe

_KEY = "huf_draft_approvals"
# Injected per run, so they differ between the parked run and the re-run; never part of the grant key.
_RUN_SCOPED_ARGS = ("agent_run_id", "conversation_id", "call_id", "tool_call_id", "agent_name")
MAX_GRANTS = 10
NONCE_TTL_SEC = 600
_NONCE_PREFIX = "huf_draft_grant:"


def _cache():
	return frappe.cache()


def _nonce_key(user: str, grant_key_: str, nonce: str) -> str:
	import hashlib

	return _NONCE_PREFIX + hashlib.sha256(f"{user}\x00{grant_key_}\x00{nonce}".encode()).hexdigest()


def issue_nonce(grant_key_: str, agent: str | None = None) -> str:
	"""Store a one-time nonce for this user and grant key; the caller puts it in the parked card."""
	import json
	import secrets

	nonce = secrets.token_urlsafe(24)
	cache = _cache()
	cache.set(
		cache.make_key(_nonce_key(frappe.session.user, grant_key_, nonce), shared=True),
		json.dumps({"agent": agent or ""}),
		ex=NONCE_TTL_SEC,
	)
	return nonce


def _take_nonce(grant_key_: str, nonce, agent) -> bool:
	"""Atomically delete the nonce (GETDEL) and check the agent binding; False when missing, expired or replayed."""
	import json

	if not isinstance(nonce, str) or not nonce:
		return False
	try:
		cache = _cache()
		raw = cache.getdel(cache.make_key(_nonce_key(frappe.session.user, grant_key_, nonce), shared=True))
		if raw is None:
			return False
		bound = (json.loads(raw).get("agent") or "")
	except Exception:
		return False
	return not bound or bound == (agent or "")


def clean_grants(raw) -> list[dict]:
	"""Validate the client payload: a list of ``{tool, grant_key, nonce}`` strings (JSON string accepted)."""
	import json

	if isinstance(raw, str):
		raw = json.loads(raw) if raw.strip() else []
	if not raw:
		return []
	if not isinstance(raw, list) or len(raw) > MAX_GRANTS:
		frappe.throw(frappe._("approved_calls must be a list of at most {0} entries.").format(MAX_GRANTS), frappe.ValidationError)
	out = []
	for item in raw:
		tool, digest, nonce = (item or {}).get("tool"), (item or {}).get("grant_key"), (item or {}).get("nonce")
		if not all(isinstance(v, str) and v for v in (tool, digest, nonce)):
			frappe.throw(frappe._("Each approved call needs a tool, a grant_key and a nonce."), frappe.ValidationError)
		out.append({"tool": tool, "grant_key": digest, "nonce": nonce})
	return out


def grant_key(tool_name: str, args: dict) -> str:
	"""HMAC of the tool, its bound arguments and nothing run-specific: stable across the parked run and its re-run."""
	from huf.ai import tool_confirmation as tc
	from huf.ai.tool_confirmation import flow_publish

	stable = {k: v for k, v in tc.canonical_args(args).items() if k not in _RUN_SCOPED_ARGS}
	return tc.args_hash({"tool": tool_name, "args": flow_publish.bind_request(tool_name, stable)})


def set_grants(run_id: str, grants: list[dict], agent: str | None = None) -> None:
	setattr(frappe.local, _KEY, {"run_id": run_id, "agent": agent, "grants": [dict(g) for g in grants]})


def clear_grants() -> None:
	if hasattr(frappe.local, _KEY):
		delattr(frappe.local, _KEY)


def consume(tool_name: str, args: dict, agent_run_id) -> bool:
	"""True (once) when a grant for exactly this tool and these arguments exists for this draft run."""
	state = getattr(frappe.local, _KEY, None)
	if not state or not agent_run_id or state["run_id"] != agent_run_id:
		return False
	try:
		digest = grant_key(tool_name, args)
	except Exception:
		return False
	for grant in state["grants"]:
		if grant["tool"] == tool_name and grant["grant_key"] == digest:
			state["grants"].remove(grant)
			return _take_nonce(digest, grant.get("nonce"), state.get("agent"))
	return False
