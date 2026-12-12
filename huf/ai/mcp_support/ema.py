"""Enterprise-Managed Authorization (MCP extension, ID-JAG) client, opt-in and UI-less.

Flow: the enterprise IdP exchanges the user's subject token (ID token or refresh token) for an ID-JAG
assertion (RFC 8693 token exchange, audience = the MCP authorization server issuer, resource = the MCP
resource); the MCP authorization server redeems that assertion for an access token (RFC 7523 jwt-bearer).
No browser redirect is involved. Both calls go through ``oauth_security.post_token`` (https only, SSRF
checks, DNS-pinned connection, no redirects).

Opt-in via site config ``huf_mcp_ema``::

	{"idp_token_endpoint": "https://idp.example/oauth2/token", "client_id": "<client at the IdP>",
	 "client_secret_ref": "<site_config key holding the IdP client secret>",
	 "subject_token_provider": "dotted.path.to.callable"}   # callable(user) -> token | (token, token_type)

``silent_token`` returns an access token only when the MCP authorization server advertises the id-jag
grant profile, ``huf_mcp_ema`` is configured and the provider yields a subject token for the current user.
In every other case, or on any failure, it returns None and writes nothing, so the caller falls through to
the standard authorization-code flow.

Limitation: Huf stores one OAuth token per MCP Server, not per user. A token minted for one user's
identity is therefore saved on the shared server doc (as the authorization-code flow also does). True
per-user EMA needs per-(user, server) token storage first; behaviour here stays per server.
"""

from __future__ import annotations

import base64
import json

import frappe

from huf.ai.mcp_support import oauth_security as sec

CONFIG_KEY = "huf_mcp_ema"
GRANT_PROFILE = "urn:ietf:params:oauth:grant-profile:id-jag"
TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
JWT_BEARER = "urn:ietf:params:oauth:grant-type:jwt-bearer"
ID_JAG = "urn:ietf:params:oauth:token-type:id-jag"
ID_TOKEN = "urn:ietf:params:oauth:token-type:id_token"


class EMAError(Exception):
	pass


def supports_ema(as_meta) -> bool:
	profiles = as_meta.get("authorization_grant_profiles_supported") if isinstance(as_meta, dict) else None
	return isinstance(profiles, list) and GRANT_PROFILE in profiles


def _post(endpoint: str, payload: dict, what: str) -> dict:
	payload = {k: v for k, v in payload.items() if v}
	response = sec.post_token(endpoint, payload)
	try:
		body = response.json()
	except ValueError:
		body = None
	if response.status_code >= 400 or not isinstance(body, dict) or "error" in body:
		code = body.get("error") if isinstance(body, dict) else None
		raise EMAError(f"{what} failed (HTTP {response.status_code}{', ' + str(code) if code else ''}).")
	return body


def exchange_for_id_jag(idp_token_endpoint: str, client_id: str, client_secret: str | None, subject_token: str,
		audience: str, resource: str, scope: str | None = None, subject_token_type: str = ID_TOKEN) -> str:
	"""RFC 8693 at the IdP: subject token -> ID-JAG assertion."""
	body = _post(idp_token_endpoint, {
		"grant_type": TOKEN_EXCHANGE, "subject_token": subject_token, "subject_token_type": subject_token_type,
		"requested_token_type": ID_JAG, "audience": audience, "resource": resource, "scope": scope,
		"client_id": client_id, "client_secret": client_secret}, "ID-JAG token exchange")
	if body.get("issued_token_type") != ID_JAG or not body.get("access_token"):
		raise EMAError("The IdP did not issue an ID-JAG assertion.")
	return body["access_token"]


def redeem_id_jag(token_endpoint: str, id_jag: str, client_id: str, client_secret: str | None = None,
		scope: str | None = None, resource: str | None = None) -> dict:
	"""RFC 7523 at the MCP authorization server: ID-JAG -> access token (same client auth as other flows)."""
	body = _post(token_endpoint, {
		"grant_type": JWT_BEARER, "assertion": id_jag, "client_id": client_id, "client_secret": client_secret,
		"scope": scope, "resource": resource}, "ID-JAG redemption")
	if not body.get("access_token"):
		raise EMAError("The authorization server returned no access token.")
	return body


def _claims(jwt: str) -> dict:
	try:
		segment = jwt.split(".")[1]
		return json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
	except (IndexError, ValueError, AttributeError):
		raise EMAError("The ID-JAG assertion is not a readable JWT.")


def silent_token(server, config: dict, as_meta: dict, save) -> str | None:
	"""Acquire an MCP access token via the two exchanges and store it with ``save``; None means fall back."""
	cfg = (frappe.conf or {}).get(CONFIG_KEY)
	if not (isinstance(cfg, dict) and supports_ema(as_meta)):
		return None
	try:
		provider = cfg.get("subject_token_provider")
		subject = frappe.get_attr(provider)(frappe.session.user) if provider else None
		if not subject:
			return None
		subject, subject_type = subject if isinstance(subject, tuple) else (subject, ID_TOKEN)
		if not (config.get("client_id") and as_meta.get("issuer") and config.get("token_endpoint")):
			return None
		idp_secret = frappe.conf.get(cfg["client_secret_ref"]) if cfg.get("client_secret_ref") else None
		id_jag = exchange_for_id_jag(cfg["idp_token_endpoint"], cfg["client_id"], idp_secret, subject,
			as_meta["issuer"], config["resource"], config.get("scope"), subject_type)
		if _claims(id_jag).get("client_id") != config["client_id"]:
			raise EMAError("The ID-JAG client_id claim does not match the client id used at the MCP authorization server.")
		try:
			secret = server.get_password("oauth_client_secret")
		except (frappe.AuthenticationError, frappe.DoesNotExistError, KeyError, AttributeError):  # public client
			secret = None
		token_data = redeem_id_jag(config["token_endpoint"], id_jag, config["client_id"], secret,
			config.get("scope"), config["resource"])
		save(server, token_data, ignore_permissions=True)
		return token_data["access_token"]
	except Exception as exc:  # boundary: any EMA failure must fall back to the authorization-code flow
		frappe.logger("huf").warning(f"MCP EMA skipped for {getattr(server, 'name', '?')}: {exc}")
		return None
