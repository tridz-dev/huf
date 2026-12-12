"""Security helpers for the MCP OAuth client (no frappe state; callers pass what they need).

Covers SSRF-safe requests, endpoint/redirect validation, RFC 8414/9207 issuer checks, RFC 8707 canonical
resource URIs, authorization-server discovery order, DCR secret stripping and WWW-Authenticate parsing.
"""

import re
import urllib.parse

import requests

from huf.ai.outbound.ssrf import _close_response, _send, resolve_public_ips

CALLBACK_PATH = "/mcp-oauth-callback"
_REGISTRATION_SECRETS = ("client_secret", "registration_access_token")
_MAX_REDIRECTS = 3


class UnsafeURL(ValueError):
	"""A URL the OAuth client refuses to contact."""


def is_loopback_host(host: str | None) -> bool:
	host = (host or "").lower()
	return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def require_https(url, what: str = "URL") -> str:
	if not isinstance(url, str) or urllib.parse.urlparse(url).scheme != "https":
		raise UnsafeURL(f"The {what} must use https.")
	return url


def validate_endpoint(url, what: str = "endpoint") -> str:
	"""https + every resolved address public; raises UnsafeURL."""
	require_https(url, what)
	_, error = resolve_public_ips(url)
	if error:
		raise UnsafeURL(f"Unsafe {what}: {error}")
	return url


def safe_request(method: str, url: str, follow_redirects: bool = False, **kwargs):
	"""One request pinned to the addresses that were checked; redirects are re-validated per hop or refused."""
	kwargs["allow_redirects"] = False
	for _hop in range(_MAX_REDIRECTS + 1):
		ips, error = resolve_public_ips(url)
		if error:
			raise UnsafeURL(error)
		response = _send(method, url, ips, **kwargs)
		_close_response(response)
		location = response.headers.get("Location")
		if not (follow_redirects and response.status_code in (301, 302, 303, 307, 308) and location):
			return response
		url = urllib.parse.urljoin(url, location)
	raise UnsafeURL("Too many redirects.")


def post_token(endpoint: str, payload: dict):
	"""POST to a token endpoint: https, public addresses, never follows redirects."""
	validate_endpoint(endpoint, "token endpoint")
	return safe_request("POST", endpoint, data=payload, headers={"Accept": "application/json"}, timeout=15)


def is_transient(exc: Exception) -> bool:
	"""Network errors, 5xx and 429 may succeed later; other failures are terminal (e.g. invalid_grant)."""
	if not isinstance(exc, requests.RequestException):
		return False
	response = getattr(exc, "response", None)
	return response is None or response.status_code >= 500 or response.status_code == 429


def error_code(response) -> str:
	"""Only the RFC 6749 `error` code of a failed token response; the body itself may carry secrets."""
	try:
		code = response.json().get("error")
	except Exception:  # not JSON
		code = None
	return code if isinstance(code, str) and re.fullmatch(r"[\w.-]{1,64}", code) else "unknown_error"


def canonical_resource(url: str) -> str:
	"""RFC 8707 / MCP canonical URI: lowercase scheme and host, no fragment, no trailing slash; path stays case-sensitive."""
	p = urllib.parse.urlparse((url or "").strip())
	query = f"?{p.query}" if p.query else ""
	return f"{p.scheme.lower()}://{p.netloc.lower()}{p.path.rstrip('/')}{query}"


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _public_port(parsed, default_scheme: str = "https") -> int | None:
	"""The explicit, non-default port of a parsed URL (an explicit :443 on https is no port at all)."""
	try:
		port = parsed.port
	except ValueError:
		return None
	scheme = parsed.scheme or default_scheme
	return None if port is None or port == _DEFAULT_PORTS.get(scheme) else port


def _parse_host(host: str | None):
	if not host:
		return None
	return urllib.parse.urlparse(host if "//" in host else f"//{host}")


def redirect_uri(custom: str | None, site_url: str, configured_host: str | None = None) -> str:
	"""The callback URL; https (or loopback http) and ending in /mcp-oauth-callback, else ValueError.

	Port rule: an explicit port is kept only when it is the one in the site's configured public host_name
	(`configured_host`) and the hostname matches; any other port on the site URL is an internal frappe port
	(like :8703) and is stripped. Default ports (:443 on https, :80 on http) are always stripped, so the
	callback matches the registered URI byte for byte.
	"""
	if not custom:
		parsed_site = urllib.parse.urlparse(site_url)
		configured = _parse_host(configured_host)
		keep = (
			configured is not None and _public_port(parsed_site) is not None
			and _public_port(parsed_site) == _public_port(configured)
			and (parsed_site.hostname or "").lower() == (configured.hostname or "").lower()
		)
		if parsed_site.port and not keep:
			site_url = f"{parsed_site.scheme}://{parsed_site.hostname}"
	if not custom:
		# Behind a TLS-terminating proxy frappe sees http; the public callback is https.
		parsed_site = urllib.parse.urlparse(site_url)
		if parsed_site.scheme == "http" and not is_loopback_host(parsed_site.hostname):
			site_url = site_url.replace("http://", "https://", 1)
	uri = custom or f"{site_url.rstrip('/')}{CALLBACK_PATH}"
	p = urllib.parse.urlparse(uri)
	if not (p.scheme == "https" or (p.scheme == "http" and is_loopback_host(p.hostname))):
		raise ValueError("The OAuth redirect URI must use https (http is allowed only for localhost).")
	if not p.path.endswith(CALLBACK_PATH):
		raise ValueError(f"The OAuth redirect URI must end with {CALLBACK_PATH}.")
	return uri


def as_discovery_urls(issuer: str) -> list[str]:
	"""RFC 8414 / OIDC Discovery order from MCP 2025-11-25."""
	p = urllib.parse.urlparse(issuer)
	origin, path = f"{p.scheme}://{p.netloc}", p.path.rstrip("/")
	oauth, oidc = "/.well-known/oauth-authorization-server", "/.well-known/openid-configuration"
	if path:
		return [f"{origin}{oauth}{path}", f"{origin}{oidc}{path}", f"{origin}{path}{oidc}"]
	return [f"{origin}{oauth}", f"{origin}{oidc}"]


def check_as_metadata(metadata: dict, issuer: str) -> None:
	"""Reject metadata whose issuer differs from the AS URL (RFC 8414 s3.3) or whose endpoints are unsafe."""
	if metadata.get("issuer") != issuer:  # exact string comparison, no slash tolerance
		raise UnsafeURL("Authorization server metadata issuer does not match the authorization server URL.")
	require_https(metadata.get("authorization_endpoint"), "authorization endpoint")
	validate_endpoint(metadata.get("token_endpoint"), "token endpoint")


def check_iss(pinned: dict, iss: str | None) -> None:
	"""RFC 9207: the authorization response's iss must match the issuer pinned at start."""
	issuer = pinned.get("issuer")
	if iss:
		if issuer and iss != issuer:  # exact string comparison (RFC 9207 s2.4)
			raise ValueError("OAuth issuer mismatch.")
	elif pinned.get("iss_required"):
		raise ValueError("OAuth response is missing the issuer (iss) parameter.")


def split_registration(registration: dict | None) -> tuple[dict | None, str | None]:
	"""Split a DCR response into (storable metadata without secrets, client_secret)."""
	if not registration:
		return registration, None
	public = {k: v for k, v in registration.items() if k not in _REGISTRATION_SECRETS}
	return public, registration.get("client_secret")


def _unquote(value: str) -> str:
	if len(value) >= 2 and value[0] == value[-1] == '"':
		return re.sub(r"\\(.)", r"\1", value[1:-1])
	return value


_AUTH_ITEM = re.compile(r'[\s,]*([^\s,="]+)(?:\s*=\s*("(?:[^"\\]|\\.)*"|[^\s,]*))?')


def parse_www_authenticate(header: str) -> list[dict]:
	"""Parse a WWW-Authenticate header into [{"scheme": ..., param: value}], honouring quoted values with spaces."""
	challenges, pos = [], 0
	while pos < len(header or ""):
		m = _AUTH_ITEM.match(header, pos)
		if not m:
			pos += 1
			continue
		pos = m.end()
		name, value = m.group(1), m.group(2)
		if value is None:
			challenges.append({"scheme": name})
		elif challenges:
			challenges[-1][name.lower()] = _unquote(value)
	return challenges
