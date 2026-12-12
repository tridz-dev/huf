"""Conservative read/write/destructive classifier for imported OpenAPI operations.

Pure Python: no Frappe imports, no network. Policy is deliberately biased toward
the stricter kind: anything that cannot be proven read-only is a write, and a
POST is never read unless an interactive admin explicitly overrides it.
"""

from __future__ import annotations

import re

KIND_READ = "read"
KIND_WRITE = "write"
KIND_DESTRUCTIVE = "destructive"
KINDS = (KIND_READ, KIND_WRITE, KIND_DESTRUCTIVE)

_SEVERITY = {KIND_READ: 0, KIND_WRITE: 1, KIND_DESTRUCTIVE: 2}
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
_KNOWN_METHODS = (*_SAFE_METHODS, "POST", "PUT", "PATCH", "DELETE")

# Verbs that make an operation destructive (irreversible or money/outbound side effects).
DESTRUCTIVE_VERBS = frozenset(
	{
		"delete",
		"remove",
		"cancel",
		"refund",
		"revoke",
		"purge",
		"terminate",
		"reset",
		"transfer",
		"charge",
		"pay",
		"send",
	}
)
# Verbs that make a GET unsafe to treat as read-only (still a write, not destructive).
ACTION_VERBS = frozenset(
	{
		"execute",
		"run",
		"approve",
		"submit",
		"trigger",
		"invoke",
		"sync",
		"import",
		"upload",
		"create",
		"update",
		"set",
		"assign",
		"book",
		"order",
		"notify",
		"email",
		"message",
		"post",
		"publish",
		"install",
		"enable",
		"disable",
		"start",
		"stop",
		"apply",
		"confirm",
		"accept",
		"reject",
		"close",
		"open",
		"move",
		"write",
		"save",
	}
)
# The only tokens that may justify a POST being treated as read (requires operationId match + override).
POST_READ_ALLOWLIST = frozenset({"search", "query", "list", "lookup"})

_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
_VENDOR_RISK_KEY = "x-huf-risk"


def _tokens(text: str) -> list[str]:
	return [t.lower() for t in _TOKEN_RE.findall(text or "")]


def _verb_hits(tokens: list[str], verbs: frozenset[str]) -> list[str]:
	hits = []
	for tok in tokens:
		for verb in sorted(verbs):
			if (tok == verb or tok.startswith(verb)) and verb not in hits:
				hits.append(verb)
	return hits


def _as_mapping(op) -> dict:
	if hasattr(op, "to_dict"):
		return op.to_dict()
	return dict(op)


def _tighten(current: str, proposed: str | None) -> str:
	if proposed in _SEVERITY and _SEVERITY[proposed] > _SEVERITY[current]:
		return proposed
	return current


def classify(op, *, risk_override: str | None = None, interactive: bool = False) -> dict:
	"""Return ``{"kind": read|write|destructive, "reasons": [...]}`` for one operation.

	``risk_override`` is an admin-supplied kind from a ``risk_overrides`` entry. It may
	only turn a POST into ``read`` when ``interactive`` is True, the operationId and path
	match the read allowlist, and no destructive verb is present. Otherwise it can only
	tighten the result. ``x-huf-risk`` on the operation can only tighten as well.
	"""
	if not isinstance(risk_override, str):
		risk_override = None
	try:
		data = _as_mapping(op)
	except (TypeError, ValueError):
		return {"kind": KIND_WRITE, "reasons": ["unclassifiable"]}

	method = str(data.get("method") or "").upper()
	if method not in _KNOWN_METHODS:
		return {"kind": KIND_WRITE, "reasons": [f"unknown-method:{method or 'none'}"]}

	path_tokens = _tokens(str(data.get("path") or ""))
	summary_tokens = _tokens(str(data.get("summary") or ""))
	op_id_tokens = _tokens(str(data.get("operation_id") or ""))
	all_tokens = path_tokens + summary_tokens + op_id_tokens
	reasons: list[str] = []

	destructive_hits = _verb_hits(all_tokens, DESTRUCTIVE_VERBS)
	if method == "DELETE":
		kind = KIND_DESTRUCTIVE
		reasons.append("method:DELETE")
	elif destructive_hits:
		kind = KIND_DESTRUCTIVE
		reasons.extend(f"verb:{v}" for v in destructive_hits)
	elif method in _SAFE_METHODS:
		has_body = bool(data.get("request_body"))
		extension_keys = [k for k in data if str(k).startswith("x-") and k != _VENDOR_RISK_KEY]
		action_hits = _verb_hits(all_tokens, ACTION_VERBS)
		if has_body or extension_keys or action_hits:
			kind = KIND_WRITE
			if has_body:
				reasons.append("body:present")
			if extension_keys:
				reasons.append("extension:present")
			reasons.extend(f"action:{v}" for v in action_hits)
		else:
			kind = KIND_READ
			reasons.append(f"method:{method}")
	else:
		kind = KIND_WRITE
		reasons.append(f"method:{method}")

	if risk_override == KIND_READ:
		allowlisted = bool(POST_READ_ALLOWLIST.intersection(all_tokens)) and bool(
			POST_READ_ALLOWLIST.intersection(op_id_tokens)
		)
		if method == "POST" and interactive and allowlisted and kind == KIND_WRITE:
			kind = KIND_READ
			reasons.append("override:post-read-allowlist")
		else:
			reasons.append("override:read-ignored")
	elif risk_override in _SEVERITY:
		if _SEVERITY[risk_override] > _SEVERITY[kind]:
			reasons.append(f"override:tightened-to-{risk_override}")
		kind = _tighten(kind, risk_override)

	vendor = data.get(_VENDOR_RISK_KEY)
	if vendor is not None and not isinstance(vendor, str):
		reasons.append("x-huf-risk:ignored-invalid")
		vendor = None
	if vendor is not None:
		if vendor in _SEVERITY and _SEVERITY[vendor] > _SEVERITY[kind]:
			reasons.append(f"x-huf-risk:tightened-to-{vendor}")
		elif vendor not in _SEVERITY:
			reasons.append("x-huf-risk:ignored-invalid")
		kind = _tighten(kind, vendor)

	return {"kind": kind, "reasons": reasons}
