"""Helpers that drive start -> callback -> refresh against the fakes in _fakes.py."""

import json
import urllib.parse

from huf.ai import mcp_oauth
from huf.ai.tests.regression.mcp_auth._fakes import AS_URL, CALLBACK


def manual_server(env, **kw):
    fields = dict(
        oauth_client_id="pre-client",
        oauth_authorization_endpoint=f"{AS_URL}/authorize",
        oauth_token_endpoint=f"{AS_URL}/token",
        oauth_scope="a",
    )
    fields.update(kw)
    return env.add_server(**fields)


def with_metadata(server, w):
    """Persist discovery output on the doc the way discover_mcp_server does."""
    server.oauth_metadata_json = json.dumps({
        "resource_metadata": w.prm,
        "authorization_server_metadata": w.asm,
        "client_registration": {"client_id": server.oauth_client_id},
    })
    return server


def start(env, server):
    """Run start_oauth_flow; return (params dict, state, stored state blob)."""
    out = mcp_oauth.start_oauth_flow(server.name)
    assert "auth_url" in out, out
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(out["auth_url"]).query))
    state = params["state"]
    blob = json.loads(env.cache.get_value(f"mcp_oauth_state:{state}"))
    return params, state, blob


def callback(server, state, code="CODE1"):
    return mcp_oauth.handle_oauth_callback(server_name=server.name, code=code, state=state)


def connect(env, server, **token_overrides):
    """Complete a full start + callback and return the token POST."""
    _, state, _ = start(env, server)
    out = callback(server, state)
    assert out == {"success": True}, out
    return env.net.requests_for("POST", f"{AS_URL}/token")[-1]


def form(req):
    return dict(req.data or {})


__all__ = ["CALLBACK", "callback", "connect", "form", "manual_server", "start", "with_metadata"]
