"""MCP 2025-11-25 scope selection and step-up authorization (no frappe state; callers pass what they need).

Selection order: scope from the 401 WWW-Authenticate challenge, else the PRM scopes_supported, else the
authorization server's scopes_supported. offline_access is added when the AS advertises it (and the
refresh_token grant), so OIDC-style servers issue a refresh token.

Step-up: a 403 `insufficient_scope` challenge is turned into a reauthorization request that carries the union
of the scopes already granted and the scopes the server asked for. It never retries the call.
"""

import json

from huf.ai.mcp_support.oauth_security import parse_www_authenticate

OFFLINE_ACCESS = "offline_access"
REAUTH_STATUS = "Reauthorization Required"


def _split(value) -> list[str]:
	if isinstance(value, str):
		return value.split()
	return [s for s in (value or []) if isinstance(s, str) and s]


def merge_scopes(*groups) -> list[str]:
	"""Order-preserving union of scope strings/lists."""
	seen: dict[str, None] = {}
	for group in groups:
		for scope in _split(group):
			seen.setdefault(scope)
	return list(seen)


def challenge_scopes(challenges) -> list[str]:
	"""Scopes from the first Bearer challenge that carries a scope parameter."""
	for challenge in challenges or []:
		if str(challenge.get("scheme", "")).lower() == "bearer" and challenge.get("scope"):
			return _split(challenge["scope"])
	return []


def select_scopes(challenges, resource_metadata: dict | None, as_metadata: dict | None) -> list[str]:
	as_metadata = as_metadata or {}
	scopes = (challenge_scopes(challenges) or _split((resource_metadata or {}).get("scopes_supported"))
		or _split(as_metadata.get("scopes_supported")))
	supported = _split(as_metadata.get("scopes_supported"))
	grants = as_metadata.get("grant_types_supported")
	if scopes and OFFLINE_ACCESS in supported and (grants is None or "refresh_token" in grants):
		scopes = merge_scopes(scopes, [OFFLINE_ACCESS])
	return scopes


def _response(exc):
	for err in (exc, getattr(exc, "__cause__", None)):
		resp = getattr(err, "response", None)
		if resp is not None:
			return resp
	return None


def insufficient_scope(exc) -> list[str] | None:
	"""The scopes a 403 insufficient_scope response asks for ([] if it names none), None for any other error."""
	resp = _response(exc)
	if resp is None or getattr(resp, "status_code", None) != 403:
		return None
	headers = getattr(resp, "headers", None) or {}
	for challenge in parse_www_authenticate(headers.get("WWW-Authenticate") or headers.get("www-authenticate") or ""):
		if str(challenge.get("scheme", "")).lower() == "bearer" and challenge.get("error") == "insufficient_scope":
			return _split(challenge.get("scope"))
	return None


MAX_SCOPE_COUNT = 32
MAX_SCOPE_LENGTH = 128


def _advertised_scopes(server) -> set[str]:
	"""scopes_supported from the stored PRM and AS metadata (empty when neither lists any)."""
	try:
		stored = json.loads(getattr(server, "oauth_metadata_json", None) or "{}")
	except (TypeError, ValueError):
		return set()
	if not isinstance(stored, dict):
		return set()
	found: set[str] = set()
	for key in ("resource_metadata", "authorization_server_metadata"):
		doc = stored.get(key)
		if isinstance(doc, dict):
			found.update(_split(doc.get("scopes_supported")))
	return found


def request_reauthorization(server, asked: list[str], can_read: bool = False) -> str:
	"""Store existing + challenged scopes on the server, flag it for reauthorization, return the message.

	The server is shared and the challenge comes from the (untrusted) MCP server, so: only a caller with read
	access to this OAuth MCP Server may change its stored scope or status (a low-privilege caller just gets
	the message); challenged scopes are limited to the advertised scopes_supported when the PRM/AS list any;
	scope count and length are capped; and an empty, unsupported or already-granted challenge changes nothing.
	"""
	message = ("Reauthorization required: this MCP server needs additional permission ({scope}). "
		"Open the MCP Server form and click 'Connect' to grant it.")
	advertised = _advertised_scopes(server)
	wanted = [s for s in merge_scopes(asked) if len(s) <= MAX_SCOPE_LENGTH and (not advertised or s in advertised)]
	current = merge_scopes(getattr(server, "oauth_scope", None))
	union = merge_scopes(current, wanted)
	if (not can_read or getattr(server, "auth_type", None) != "oauth" or not wanted
			or set(wanted) <= set(current) or len(union) > MAX_SCOPE_COUNT):
		return message.format(scope=" ".join(wanted) or "more scope")
	server.oauth_scope = " ".join(union)
	server.oauth_status = REAUTH_STATUS
	server.save(ignore_permissions=True)
	return message.format(scope=" ".join(wanted))
