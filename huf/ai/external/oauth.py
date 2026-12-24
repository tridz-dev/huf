"""OAuth discovery for the two MCP endpoints: the gateway and ``/huf/api/v1/mcp``.

Frappe already provides the OAuth server (authorization, token with PKCE, dynamic client
registration, bearer validation). This module adds only what MCP clients need to find it: a
protected-resource metadata document per endpoint whose ``resource`` is that endpoint's own URL, and
a ``WWW-Authenticate`` challenge on 401 responses that points at that document.

``/huf/api/v1/mcp`` advertises ``API_SCOPES`` only. A token for it must be granted those scopes by
name; the catch-all ``all`` scope is refused there (``huf.api.v1.auth.resolve_mcp_principal``).
"""

from __future__ import annotations

import frappe
from frappe.rate_limiter import rate_limit

RESOURCE_PATH = "/api/method/huf.ai.external.gateway.mcp"
METADATA_PATH = "/api/method/huf.ai.external.oauth.protected_resource"
RESOURCE_NAME = "Huf MCP gateway"

API_RESOURCE_PATH = "/huf/api/v1/mcp"
API_METADATA_PATH = "/api/method/huf.ai.external.oauth.api_protected_resource"
API_RESOURCE_NAME = "Huf MCP API"
# Every scope the tools and skills on /huf/api/v1/mcp check. A token is never honoured beyond these.
API_SCOPES = (
	"mcp:read",
	"skills:read",
	"agents:read",
	"agents:run",
	"conversations:read",
	"knowledge:read",
	"procedures:run",
	"flows:run",
)


def resource_url(base: str) -> str:
	return base.rstrip("/") + RESOURCE_PATH


def metadata_url(base: str) -> str:
	return base.rstrip("/") + METADATA_PATH


def challenge_header(base: str) -> str:
	return f'Bearer resource_metadata="{metadata_url(base)}"'


def api_resource_url(base: str) -> str:
	return base.rstrip("/") + API_RESOURCE_PATH


def api_metadata_url(base: str) -> str:
	return base.rstrip("/") + API_METADATA_PATH


def api_challenge_header(base: str, error: str | None = None) -> str:
	"""Challenge for ``/huf/api/v1/mcp``. It names the scopes, so a client does not fall back to ``all``."""
	parts = [f'error="{error}"'] if error else []
	parts += [f'resource_metadata="{api_metadata_url(base)}"', f'scope="{" ".join(API_SCOPES)}"']
	return "Bearer " + ", ".join(parts)


def build_api_metadata(base: str) -> dict:
	"""Protected-resource metadata (RFC 9728) for ``/huf/api/v1/mcp``."""
	return {
		**build_metadata(base, list(API_SCOPES)),
		"resource": api_resource_url(base),
		"resource_name": API_RESOURCE_NAME,
	}


def build_metadata(base: str, scopes: list[str] | None = None) -> dict:
	"""Protected-resource metadata (RFC 9728) for the gateway. The site is its own authorization server."""
	doc = {
		"resource": resource_url(base),
		"authorization_servers": [base.rstrip("/")],
		"bearer_methods_supported": ["header"],
		"resource_name": RESOURCE_NAME,
	}
	if scopes:
		doc["scopes_supported"] = scopes
	return doc


_PUBLIC_METADATA_KEYS = frozenset(
	{"resource", "authorization_servers", "bearer_methods_supported", "resource_name", "scopes_supported"}
)


def _verify_public_metadata(doc: dict) -> dict:
	"""The unauthenticated answer may carry only the documented public keys."""
	extra = set(doc) - _PUBLIC_METADATA_KEYS
	if extra:
		frappe.throw(frappe._("Unexpected metadata keys."), frappe.PermissionError)
	return doc


def _configured_scopes() -> list[str]:
	raw = frappe.get_cached_value("OAuth Settings", "OAuth Settings", "scopes_supported") or ""
	return [line.strip() for line in raw.splitlines() if line.strip()]


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=60)
def protected_resource() -> None:
	"""Serve the gateway's protected-resource metadata as the whole response body."""
	frappe.local.allow_cors = "*"
	frappe.local.response.update(_verify_public_metadata(build_metadata(frappe.utils.get_url(), _configured_scopes())))


@frappe.whitelist(allow_guest=True, methods=["GET"])
@rate_limit(limit=60, seconds=60)
def api_protected_resource() -> None:
	"""Serve the protected-resource metadata of ``/huf/api/v1/mcp`` as the whole response body."""
	frappe.local.allow_cors = "*"
	frappe.local.response.update(_verify_public_metadata(build_api_metadata(frappe.utils.get_url())))


def set_insufficient_scope_challenge() -> None:
	"""Tell the client of a refused ``/huf/api/v1/mcp`` token which scopes to ask for (RFC 6750)."""
	frappe.local.response_headers.set(
		"WWW-Authenticate", api_challenge_header(frappe.utils.get_url(), "insufficient_scope")
	)


def add_auth_challenge(response=None, request=None) -> None:
	"""after_request hook: advertise the metadata document on 401 answers from the MCP endpoints.

	On the gateway a Guest 403 becomes 401 first; the v1 router already answers Guest with 401."""
	if request is None or response is None:
		return
	path = request.path.rstrip("/")
	if path == API_RESOURCE_PATH:
		if response.status_code == 401:
			frappe.local.response_headers.set(
				"WWW-Authenticate", api_challenge_header(frappe.utils.get_url())
			)
		return
	if path != RESOURCE_PATH:
		return
	if response.status_code == 403 and frappe.session.user == "Guest":
		# Frappe answers a Guest calling a non-guest method with 403; MCP clients need 401 to start login.
		response.status_code = 401
	if response.status_code != 401:
		return
	frappe.local.response_headers.set("WWW-Authenticate", challenge_header(frappe.utils.get_url()))
