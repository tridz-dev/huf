"""
MCP OAuth 2.1 + PKCE support for Huf's MCP client.

Implements:
  - Authorization Code flow with PKCE (S256)
  - Token storage in encrypted Password fields on MCP Server
  - Proactive token refresh (5-minute buffer)
  - Org-level tokens (one per MCP Server doc, not per Frappe user)

No CLI, no subprocesses, no vendor-specific code.
"""

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.parse
import uuid
from datetime import timedelta
from typing import Optional

import frappe
from frappe import _
from frappe.utils import add_to_date, get_datetime, now_datetime

from huf.ai.mcp_connection_resolver import discover_mcp_server
from huf.ai.mcp_support import ema, oauth_security as sec


# --------------------------------------------------------------------------- #
# Public API                                                                   #
# --------------------------------------------------------------------------- #

@frappe.whitelist()
def start_oauth_flow(server_name: str) -> dict:
    """
    Build the OAuth authorization URL for the given MCP Server and return it.
    Stores the PKCE code_verifier and state in Redis (TTL 10 min) so the
    callback can validate and complete the exchange.

    If OAuth endpoints are not manually configured, discovery is attempted
    automatically.

    Returns:
        {"auth_url": "<url>"}  on success
        {"error": "<message>"} on failure
    """
    if not frappe.has_permission("MCP Server", "write", server_name):
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    try:
        server = frappe.get_doc("MCP Server", server_name)
        config = _get_effective_oauth_config(server)
        _require_oauth_config(server, config)
        sec.require_https(config["authorization_endpoint"], "authorization endpoint")
        as_metadata = _stored_metadata(server).get("authorization_server_metadata") or {}
        if as_metadata and "S256" not in (as_metadata.get("code_challenge_methods_supported") or []):
            raise ValueError("Authorization server does not support PKCE S256.")

        code_verifier = _generate_code_verifier()
        code_challenge = _derive_code_challenge(code_verifier)
        state = secrets.token_urlsafe(32)
        redirect_uri = _get_redirect_uri(server)

        # Persist verifier + state in Redis; callback retrieves by state. The endpoints, client and
        # redirect URI are pinned here so the callback cannot be redirected by a mid-flow config edit.
        frappe.cache().set_value(
            f"mcp_oauth_state:{state}",
            json.dumps({
                "server_name": server_name,
                "code_verifier": code_verifier,
                "user": frappe.session.user,
                "site": frappe.local.site,
                "token_endpoint": config["token_endpoint"],
                "client_id": config["client_id"],
                "redirect_uri": redirect_uri,
                "resource": config["resource"],
                "issuer": as_metadata.get("issuer"),
                "iss_required": bool(as_metadata.get("authorization_response_iss_parameter_supported")),
            }),
            expires_in_sec=600,
        )

        params = {
            "response_type": "code",
            "client_id": config["client_id"],
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        if config.get("scope"):
            params["scope"] = config["scope"]

        # RFC 8707 resource indicator
        params["resource"] = config["resource"]

        if config.get("extra_authorize_params"):
            try:
                extra_params = json.loads(config["extra_authorize_params"])
                if isinstance(extra_params, dict):
                    params = {**extra_params, **params}  # extras never override protocol parameters
            except (json.JSONDecodeError, TypeError, ValueError) as e:
                frappe.logger("huf").warning(f"Invalid JSON in oauth_extra_authorize_params for {server_name}: {e!s}")

        auth_url = config["authorization_endpoint"] + "?" + urllib.parse.urlencode(params)
        return {"auth_url": auth_url}

    except (frappe.PermissionError, ValueError, KeyError) as exc:
        frappe.logger("huf").warning(f"OAuth start_flow validation error for {server_name}: {exc!s}")
        return {"error": str(exc)}
    except Exception as exc:  # boundary exception handler: OAuth start_flow endpoint
        frappe.log_error("MCP OAuth", message=f"MCP OAuth start_flow error for {server_name}: {exc}")
        return {"error": str(exc)}


@frappe.whitelist()
def resolve_and_start_oauth_flow(server_name: str) -> dict:
    """
    Discover OAuth settings from the MCP server URL, persist them, then start
    the OAuth authorization flow.

    This is the single entry point for the Connect button in both the frontend
    and the backend form.  If the MCP Server document already has a complete
    manual OAuth configuration (client_id + authorization_endpoint +
    token_endpoint), discovery is skipped and the flow starts immediately.
    Otherwise, discovery is attempted and, if available, Dynamic Client
    Registration is performed before starting OAuth.
    """
    if not frappe.has_permission("MCP Server", "write", server_name):
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    try:
        server = frappe.get_doc("MCP Server", server_name)

        # If the admin has already configured OAuth endpoints and a client_id,
        # do not run URL-first discovery; use the manual configuration.
        if _has_manual_oauth_config(server):
            return start_oauth_flow(server_name)

        discovery = discover_mcp_server(server_name)
        if discovery.get("error"):
            return {"error": discovery["error"]}
        if discovery.get("discovery_status") != "Ready":
            return {"error": discovery.get("discovery_error") or "OAuth discovery failed."}

        return start_oauth_flow(server_name)

    except (frappe.PermissionError, ValueError, KeyError) as exc:
        frappe.logger("huf").warning(f"OAuth resolve error for {server_name}: {exc!s}")
        return {"error": str(exc)}
    except Exception as exc:  # boundary exception handler: OAuth resolve_and_start endpoint
        frappe.log_error("MCP OAuth", message=f"MCP OAuth resolve_and_start error for {server_name}: {exc}")
        return {"error": str(exc)}


@frappe.whitelist(allow_guest=False)
def handle_oauth_callback(server_name: str, code: str, state: str, iss: Optional[str] = None) -> dict:
    """
    Exchange the authorization code for tokens and save them encrypted on the
    MCP Server doc. Called by the OAuth callback www page.

    Returns:
        {"success": True}  on success
        {"error": "<message>"} on failure
    """
    try:
        # Retrieve and validate state from Redis
        cache_key = f"mcp_oauth_state:{state}"
        cached_raw = frappe.cache().get_value(cache_key)
        if not cached_raw:
            return {"error": "OAuth state expired or invalid. Please try connecting again."}

        cached = json.loads(cached_raw)
        if cached.get("server_name") != server_name:
            return {"error": "OAuth state mismatch."}
        if cached.get("user") != frappe.session.user:
            return {"error": "OAuth user mismatch."}
        if cached.get("site") != frappe.local.site:
            return {"error": "OAuth site mismatch."}

        code_verifier = cached["code_verifier"]
        frappe.cache().delete_key(cache_key)  # One-time use
        sec.check_iss(cached, iss)

        server = frappe.get_doc("MCP Server", server_name)
        config = {**_get_effective_oauth_config(server), **{k: cached[k] for k in ("token_endpoint", "client_id", "resource")}}
        redirect_uri = cached["redirect_uri"]

        if not frappe.has_permission("MCP Server", "write", server_name):
            return {"error": "Not permitted to update MCP Server."}

        token_data = _exchange_code_for_tokens(server, config, code, code_verifier, redirect_uri)
        _save_tokens(server, token_data)

        # Explicit commit required here because this is invoked via a GET request
        # to a Web Page (www/mcp_oauth_callback.py), which Frappe rolls back by default.
        frappe.db.commit() # nosemgrep

        return {"success": True}

    except (frappe.PermissionError, ValueError, KeyError, json.JSONDecodeError) as exc:
        frappe.logger("huf").warning(f"OAuth callback validation error for {server_name}: {exc!s}")
        return {"error": str(exc)}
    except Exception as exc:  # boundary exception handler: OAuth callback endpoint
        frappe.log_error("MCP OAuth", message=f"MCP OAuth callback error for {server_name}: {exc}")
        return {"error": str(exc)}


@frappe.whitelist()
def disconnect_oauth(server_name: str) -> dict:
    """Clear OAuth tokens and reset status to Not Connected."""
    if not frappe.has_permission("MCP Server", "write", server_name):
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    try:
        server = frappe.get_doc("MCP Server", server_name)
        server.oauth_access_token = ""
        server.oauth_refresh_token = ""
        server.oauth_token_expires_at = None
        server.oauth_status = "Not Connected"
        server.save()
        return {"success": True}
    except (frappe.AuthenticationError, frappe.DoesNotExistError, frappe.ValidationError, ValueError, KeyError) as exc:
        frappe.logger("huf").warning(f"Disconnect OAuth warning for {server_name}: {exc!s}")
        return {"error": str(exc)}
    except Exception as exc:  # boundary exception handler: disconnect_oauth endpoint
        return {"error": str(exc)}


@frappe.whitelist()
def get_oauth_status(server_name: str) -> dict:
    """Return the current OAuth connection status (for form refresh)."""
    if not frappe.has_permission("MCP Server", "read", server_name):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    status = frappe.db.get_value("MCP Server", server_name, "oauth_status") or "Not Connected"
    return {"status": status}


def get_valid_access_token(server_name: str) -> str:
    """
    Return a valid access token for the given MCP Server.
    Refreshes automatically if the token expires within 5 minutes.
    Raises ValueError if not connected or refresh fails.

    Called from mcp_client._build_mcp_headers() — NOT whitelisted (internal).
    """
    server = frappe.get_doc("MCP Server", server_name)

    access_token = server.get_password("oauth_access_token")
    if not access_token or _is_token_expiring_soon(server):  # opt-in Enterprise-Managed Authorization first
        as_meta = _stored_metadata(server).get("authorization_server_metadata") or {}
        ema_token = ema.silent_token(server, _get_effective_oauth_config(server), as_meta, _save_tokens)
        if ema_token:
            return ema_token
    if not access_token:
        raise ValueError(
            f"MCP Server '{server_name}' is not connected via OAuth. "
            "Go to the MCP Server form and click 'Connect'."
        )

    # Proactively refresh if expiring within 5 minutes
    if _is_token_expiring_soon(server):
        try:
            access_token = refresh_oauth_token(server_name)
        except Exception as exc:  # boundary exception handler: proactive refresh fallback
            frappe.log_error("MCP OAuth", message=f"MCP OAuth proactive refresh failed for {server_name}: {exc}")
            # Return existing token — it may still work for a few minutes
            # (executor will get a 401 and retry once)

    return access_token


_REFRESH_LOCK_TTL_SECONDS = 60
_REFRESH_LOCK_WAIT_SECONDS = 30
_REFRESH_LOCK_POLL_SECONDS = 0.25


def _refresh_lock_key(server_name: str) -> str:
    return f"mcp_oauth_refresh:{getattr(frappe.local, 'site', '')}:{server_name}"


def refresh_oauth_token(server_name: str) -> str:
    """
    Use the stored refresh_token to get a new access token.
    Updates the stored tokens on success.
    Sets oauth_status = "Token Expired" on failure.
    Returns the new access token string.

    Serialized per MCP Server: refresh tokens may be single-use (rotated), so two
    concurrent refreshes would invalidate each other. A caller that had to wait for
    the lock and finds the access token already replaced reuses it instead of
    refreshing again.
    """
    lock_key = _refresh_lock_key(server_name)
    lock_value = uuid.uuid4().hex
    # The token the caller saw fail; a waiter that finds it replaced reuses the new one.
    token_before = _read_access_token(server_name)

    deadline = time.monotonic() + _REFRESH_LOCK_WAIT_SECONDS
    while not frappe.cache().set(lock_key, lock_value, ex=_REFRESH_LOCK_TTL_SECONDS, nx=True):
        if time.monotonic() >= deadline:
            raise ValueError(f"Timed out waiting for another token refresh of MCP Server '{server_name}'.")
        time.sleep(_REFRESH_LOCK_POLL_SECONDS)

    try:
        token_now = _read_access_token(server_name)
        if token_now and token_now != token_before:
            return token_now
        return _refresh_oauth_token_unlocked(server_name)
    finally:
        # Only release a lock we still own: after TTL expiry another caller may hold it.
        if frappe.cache().get(lock_key) in (lock_value, lock_value.encode()):
            frappe.cache().delete(lock_key)


def _read_access_token(server_name: str):
    try:
        return frappe.get_doc("MCP Server", server_name).get_password("oauth_access_token")
    except Exception:  # boundary: token read is advisory for the lock fast-path
        return None


def _refresh_oauth_token_unlocked(server_name: str) -> str:
    server = frappe.get_doc("MCP Server", server_name)
    config = _get_effective_oauth_config(server)

    try:
        refresh_token = server.get_password("oauth_refresh_token")
    except (frappe.AuthenticationError, frappe.DoesNotExistError, KeyError, AttributeError):  # optional refresh token lookup
        refresh_token = None

    if not refresh_token:
        _set_expired_status(server, ignore_permissions=True)
        raise ValueError(f"No refresh token stored for MCP Server '{server_name}'.")

    if not config.get("token_endpoint") or not config.get("client_id"):
        _set_expired_status(server, ignore_permissions=True)
        raise ValueError(f"OAuth configuration missing for MCP Server '{server_name}'.")

    try:
        payload = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": config["client_id"],
            "resource": config["resource"],
        }
        client_secret = None
        try:
            client_secret = server.get_password("oauth_client_secret")
        except (frappe.AuthenticationError, frappe.DoesNotExistError, KeyError, AttributeError):  # PKCE public clients may omit client_secret
            client_secret = None
        if client_secret:
            payload["client_secret"] = client_secret

        response = sec.post_token(config["token_endpoint"], payload)
        response.raise_for_status()
        token_data = response.json()

        if "error" in token_data:
            raise ValueError(token_data.get("error_description", token_data["error"]))

        _save_tokens(server, token_data, ignore_permissions=True)
        return server.get_password("oauth_access_token")

    except Exception as exc:  # boundary exception handler: token refresh endpoint call
        if not sec.is_transient(exc):  # network errors, 5xx and 429 keep the connection so auto-refresh retries
            _set_expired_status(server, ignore_permissions=True)
        raise


def auto_refresh_oauth_tokens():
    """
    Scheduled job (hourly) — refresh tokens that expire within the next hour.
    Registered in hooks.py under scheduler_events.hourly.
    """
    servers = frappe.get_all(
        "MCP Server",
        filters={"enabled": 1, "auth_type": "oauth", "oauth_status": "Connected"},
        fields=["name", "oauth_token_expires_at"],
    )
    for s in servers:
        if _is_token_expiring_soon(s, buffer_minutes=65):
            try:
                refresh_oauth_token(s.name)
            except Exception as exc:  # boundary exception handler: scheduled auto-refresh job
                frappe.log_error("MCP OAuth Auto Refresh", message=f"Auto refresh failed for {s.name}: {exc}")


# --------------------------------------------------------------------------- #
# Private helpers                                                              #
# --------------------------------------------------------------------------- #

def _generate_code_verifier() -> str:
    """Generate a 64-byte URL-safe code verifier per RFC 7636."""
    return base64.urlsafe_b64encode(os.urandom(64)).rstrip(b"=").decode()


def _derive_code_challenge(verifier: str) -> str:
    """Derive S256 code challenge from verifier."""
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _get_redirect_uri(server=None) -> str:
    """Build the absolute OAuth callback URL for this site, or use a custom one if configured."""
    return sec.redirect_uri(getattr(server, "oauth_redirect_uri", None), frappe.utils.get_url(), frappe.conf.get("host_name"))


def _exchange_code_for_tokens(server, config: dict, code: str, code_verifier: str, redirect_uri: str) -> dict:
    """POST to token endpoint to exchange authorization code for tokens."""
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": config["client_id"],
        "code_verifier": code_verifier,
        "resource": config["resource"],
    }
    client_secret = None
    try:
        client_secret = server.get_password("oauth_client_secret")
    except (frappe.AuthenticationError, frappe.DoesNotExistError, AttributeError, KeyError) as exc:  # non-critical cleanup
        frappe.logger("huf").debug(f"Helper exception ignored: {exc!s}")
    if client_secret:
        payload["client_secret"] = client_secret

    response = sec.post_token(config["token_endpoint"], payload)

    if response.status_code >= 300:  # redirects are never followed; the body may carry secrets, so only the code is kept
        raise ValueError(f"Token error HTTP {response.status_code}: {sec.error_code(response)}")

    data = response.json()

    if "error" in data:
        raise ValueError(f"Token error: {data.get('error_description', data['error'])}")
    if "access_token" not in data:
        raise ValueError("Token endpoint did not return an access_token.")

    return data


def _save_tokens(server, token_data: dict, ignore_permissions: bool = False):
    """Persist access_token, refresh_token, expiry and status to the server doc."""
    expires_in = token_data.get("expires_in")
    expires_at = add_to_date(now_datetime(), seconds=int(expires_in)) if expires_in else None

    access_token = token_data.get("access_token")

    server.oauth_access_token = access_token
    if token_data.get("refresh_token"):
        server.oauth_refresh_token = token_data["refresh_token"]
    server.oauth_token_expires_at = expires_at
    server.oauth_status = "Connected"
    # ignore_permissions is used only for automatic system-level token refresh
    # (scheduled job or proactive refresh during MCP tool execution) where no
    # end-user is directly editing the MCP Server document.
    server.save(ignore_permissions=ignore_permissions)


def _is_token_expiring_soon(server_or_row, buffer_minutes: int = 5) -> bool:
    """Return True if the token expires within buffer_minutes."""
    expires_at = getattr(server_or_row, "oauth_token_expires_at", None)
    if not expires_at:
        return False
    threshold = add_to_date(now_datetime(), minutes=buffer_minutes)
    return get_datetime(expires_at) <= get_datetime(threshold)


def _set_expired_status(server, ignore_permissions: bool = False):
    try:
        server.oauth_status = "Token Expired"
        # ignore_permissions is kept for automatic refresh failures in system
        # contexts (scheduler or tool execution) where the current user may not
        # have write access to the MCP Server configuration document.
        server.save(ignore_permissions=ignore_permissions)
    except (frappe.AuthenticationError, frappe.DoesNotExistError, frappe.ValidationError, frappe.PermissionError, AttributeError, KeyError) as exc:  # non-critical cleanup
        frappe.logger("huf").debug(f"Helper exception ignored: {exc!s}")


def _stored_metadata(server) -> dict:
    try:
        metadata = json.loads(getattr(server, "oauth_metadata_json", None) or "{}")
    except (TypeError, ValueError):
        return {}
    return metadata if isinstance(metadata, dict) else {}


def _get_effective_oauth_config(server) -> dict:
    """
    Return effective OAuth config. Manual fields override discovered values.
    Discovered values come from mcp_connection_resolver and are stored on the doc.
    """
    metadata = _stored_metadata(server)

    resource_metadata = metadata.get("resource_metadata") or {}
    auth_metadata = metadata.get("authorization_server_metadata") or {}
    registration = metadata.get("client_registration") or {}

    discovered = {
        "authorization_endpoint": auth_metadata.get("authorization_endpoint"),
        "token_endpoint": auth_metadata.get("token_endpoint"),
        "registration_endpoint": auth_metadata.get("registration_endpoint"),
        "client_id": registration.get("client_id"),
        "resource": sec.canonical_resource(resource_metadata.get("resource") or server.server_url),
        "scope": None,
    }

    # Prefer manual overrides
    return {
        "authorization_endpoint": server.oauth_authorization_endpoint or discovered["authorization_endpoint"],
        "token_endpoint": server.oauth_token_endpoint or discovered["token_endpoint"],
        "registration_endpoint": server.oauth_registration_endpoint or discovered["registration_endpoint"],
        "client_id": server.oauth_client_id or discovered["client_id"],
        "resource": discovered["resource"],
        "scope": server.oauth_scope or discovered["scope"],
        "extra_authorize_params": getattr(server, "oauth_extra_authorize_params", None),
    }


def _require_oauth_config(server, config: dict = None):
    """Raise a descriptive error if mandatory OAuth fields are missing."""
    if config is None:
        config = _get_effective_oauth_config(server)
    missing = []
    if not config.get("authorization_endpoint"):
        missing.append("Authorization Endpoint")
    if not config.get("token_endpoint"):
        missing.append("Token Endpoint")
    if not config.get("client_id"):
        missing.append("Client ID")
    if missing:
        raise ValueError(f"Missing OAuth configuration: {', '.join(missing)}")


def _has_manual_oauth_config(server) -> bool:
    """Return True when the server doc has a complete manual OAuth configuration."""
    return bool(
        server.oauth_client_id
        and server.oauth_authorization_endpoint
        and server.oauth_token_endpoint
    )
